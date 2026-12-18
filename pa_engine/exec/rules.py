"""Position management rules as pure functions (same code for sim and MT5)."""
from __future__ import annotations

import numpy as np

from pa_engine.config import ExitParams
from pa_engine.core.types import Position
from pa_engine.features.compute import Features


def tp_stages(ex: ExitParams) -> list[tuple[float, float]]:
    """Partial-exit ladder as [(frac, r_multiple), ...]; the runner keeps the rest.

    tp1 is always the first stage; tp2/tp3 are optional. Fractions are rescaled
    when they would leave nothing for the runner.
    """
    out: list[tuple[float, float]] = []
    if 0 < ex.tp1_frac < 1 and ex.tp1_r > 0:
        out.append((float(ex.tp1_frac), float(ex.tp1_r)))
    for frac, r in ((ex.tp2_frac, ex.tp2_r), (ex.tp3_frac, ex.tp3_r)):
        if r > 0 and 0 < frac < 1:
            out.append((float(frac), float(r)))
    total = sum(f for f, _ in out)
    if total >= 1:
        scale = 0.999 / total
        out = [(f * scale, r) for f, r in out]
    return out


def build_legs(entry: float, side: int, risk: float, tp_remote: float, ex: ExitParams) -> list:
    """Legs for one position: staged partials first, then the runner to tp_remote."""
    from pa_engine.core.types import Leg

    stages = tp_stages(ex)
    legs = [Leg(frac=f, tp=entry + side * r * risk) for f, r in stages]
    rest = 1.0 - sum(f for f, _ in stages)
    legs.append(Leg(frac=max(rest, 0.001), tp=tp_remote))
    return legs


def stages_done(pos: Position) -> int:
    """How many ladder partials have filled (the runner is not counted)."""
    return sum(1 for leg in pos.legs[:-1] if leg.closed)


def _tier_gap(ex: ExitParams, pos: Position) -> float:
    """Trail width for the runner based on how far the trade has run, in R.

    Tiers are keyed on pos.best (most favourable price seen) so they fire when price
    reaches trail_tier2_r / trail_tier3_r, independent of how many legs have filled.
    """
    risk = max(pos.init_risk, 1e-12)
    run_r = pos.side * (pos.best - pos.fill_price) / risk
    if ex.post_trail_gap_tp3 is not None and ex.trail_tier3_r > 0 and run_r >= ex.trail_tier3_r:
        return float(ex.post_trail_gap_tp3)
    if ex.post_trail_gap_tp2 is not None and ex.trail_tier2_r > 0 and run_r >= ex.trail_tier2_r:
        return float(ex.post_trail_gap_tp2)
    return float(ex.post_trail_gap)


def _atr_scale(f: Features, i: int, window: int, lo: float, hi: float) -> float:
    """ATR at closed index i / preceding rolling median, clipped.

    Missing closed history (including i=-1 before the first close) uses 1.0.
    """
    if window <= 0 or i < 0 or i >= len(f.atr):
        return 1.0
    atr = np.asarray(f.atr, float)
    if not np.isfinite(atr[i]) or atr[i] <= 0:
        return 1.0
    lo_i = max(0, i - window)
    base = np.nanmedian(atr[lo_i:i]) if i > lo_i else np.nan
    if not np.isfinite(base) or base <= 0:
        return 1.0
    return float(min(max(atr[i] / base, lo), hi))


def tier_gap_scaled(ex: ExitParams, pos: Position, f: Features, i: int) -> float:
    """Tier gap with the ATR scale applied (PA/ATR magnitude study)."""
    gap = _tier_gap(ex, pos)
    window = int(getattr(ex, "trail_gap_atr_scale", 0) or 0)
    if window <= 0:
        return gap
    m = _atr_scale(f, i, window,
                   float(getattr(ex, "trail_gap_scale_lo", 0.7)),
                   float(getattr(ex, "trail_gap_scale_hi", 1.5)))
    return gap * m

def breakeven_sl(pos: Position, ex: ExitParams) -> float | None:
    if not ex.be_after_tp1:
        return None
    be = pos.fill_price + pos.side * ex.be_offset_r * pos.init_risk
    return be if pos.side * (be - pos.sl) > 0 else None


def pre_be_distance(pos: Position, ex: ExitParams) -> float | None:
    """Favourable price distance from entry that arms pre-TP1 protection, or None when off."""
    if ex.pre_be == "off":
        return None
    # A deliberately wide stop (downtrend-wide longs) must be allowed to breathe:
    # locking it to pre_be_lock_r would reintroduce the tight stop it was widened from.
    skip = float(getattr(ex, "pre_be_skip_stop_atr", 0.0) or 0.0)
    if skip > 0:
        atr = float((pos.signal.meta.get("features") or {}).get("atr") or 0.0)
        if atr > 0 and pos.init_risk / atr > skip:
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


def _pre_be_lock_level(pos: Position, ex: ExitParams) -> float | None:
    """Where the pre-TP1 lock parks the stop, adverse to the fill.

    pre_be_lock_atr > 0 wins: the lock sits that many ATR below the fill (above for
    shorts), so its *price* width is constant across trades instead of its R width.
    """
    k = float(getattr(ex, "pre_be_lock_atr", 0.0) or 0.0)
    if k > 0:
        atr = float((pos.signal.meta.get("features") or {}).get("atr") or 0.0)
        if atr > 0:
            return pos.fill_price - pos.side * k * atr
    return pos.fill_price + pos.side * ex.pre_be_lock_r * pos.init_risk


def pre_be_sl(pos: Position, ex: ExitParams) -> float | None:
    """New stop once ``pos.best`` reached the pre-TP1 trigger; None when not armed or not tighter."""
    if pos.tp1_done or pos.protected:
        return None
    dist = pre_be_distance(pos, ex)
    if dist is None or pos.side * (pos.best - pos.fill_price) < dist - 1e-12:
        return None
    sl = _pre_be_lock_level(pos, ex)
    if sl is None:
        return None
    return sl if pos.side * (sl - pos.sl) > 0 else None


def ratchet_sl(pos: Position, ex: ExitParams) -> float | None:
    """Tick-level stop: pre-TP1 lock + ratchet once armed, runner ratchet after TP1. None when nothing to move.

    Moves smaller than ``trail_min_step`` are skipped, except the first pre-TP1 lock.
    """
    unit = abs(pos.signal.tp1 - pos.fill_price)
    if pos.tp1_done:
        gap = _tier_gap(ex, pos)
        if gap <= 0:
            return None
        cand = pos.best - pos.side * gap * unit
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


def struct_tighten_sl(pos: Position, f: Features, i: int, ex: ExitParams) -> float | None:
    """PA p51 section 8: after a strong move, park the stop outside the last opposite swing.

    Once the trade has run struct_arm_r in R, move the stop to the most recent
    opposite swing (last_sl for longs, last_sh for shorts) offset by
    struct_buffer_atr ATR. Only tightens, only on the profitable side, pre-TP1 only.
    """
    arm = float(getattr(ex, "struct_arm_r", 0.0) or 0.0)
    if arm <= 0 or pos.tp1_done:
        return None
    risk = max(pos.init_risk, 1e-12)
    run_r = pos.side * (pos.best - pos.fill_price) / risk
    if run_r < arm:
        return None
    level = f.last_sl[i] if pos.side == 1 else f.last_sh[i]
    if not np.isfinite(level):
        return None
    atr = float(f.atr[i])
    if not atr > 0:
        return None
    cand = float(level) - pos.side * float(getattr(ex, "struct_buffer_atr", 0.1)) * atr
    if pos.side * (cand - pos.sl) <= 0:
        return None
    if pos.side * (cand - pos.fill_price) <= 0:
        return None
    return cand

def pre_be_struct_sl2(pos: Position, f: Features, i: int, close: float, ex: ExitParams) -> float | None:
    """Arm the pre-TP1 lock once the close clears the last opposite swing (PA p51 section 8)."""
    if pos.tp1_done or pos.protected:
        return None
    if float(getattr(ex, "pre_be_struct", 0.0) or 0.0) <= 0:
        return None
    level = f.last_sh[i] if pos.side == 1 else f.last_sl[i]
    if not np.isfinite(level):
        return None
    atr = float(f.atr[i])
    if not atr > 0:
        return None
    buf = float(getattr(ex, "struct_buffer_atr", 0.1)) * atr
    if pos.side * (close - (float(level) + pos.side * buf)) <= 0:
        return None
    sl = _pre_be_lock_level(pos, ex)
    if sl is None:
        return None
    if pos.side * (sl - pos.sl) <= 0:
        return None
    return sl

def ratchet_sl_scaled(pos: Position, ex: ExitParams, f: Features, i: int) -> float | None:
    """ratchet_sl with the ATR-scaled tier gap applied to the runner leg.

    i is the latest fully closed feature index available at the decision time.
    During execution bar j, callers must pass j-1, including for M15 fallback.
    """
    unit = abs(pos.signal.tp1 - pos.fill_price)
    if not pos.tp1_done:
        return ratchet_sl(pos, ex)
    gap = tier_gap_scaled(ex, pos, f, i)
    if gap <= 0:
        return None
    cand = pos.best - pos.side * gap * unit
    if pos.side * (cand - pos.sl) < ex.trail_min_step * unit - 1e-12:
        return None
    return cand
