"""Lot sizing for live orders (backtests work in R and do not need lots)."""
from __future__ import annotations

import math

from pa_engine.data.store import SymbolSpec


def _floor_step(x: float, step: float) -> float:
    return math.floor(x / step + 1e-9) * step


def size_lots(
    spec: SymbolSpec,
    *,
    equity: float,
    risk_pct: float,
    stop_distance: float,
    tp1_frac: float,
    max_overshoot: float,
) -> tuple[float, float, str | None]:
    """Return (total_lots, tp1_partial_lots, reject_reason) for one order.

    ``tp1_partial_lots`` is what the engine closes at TP1. When the size is too
    small to split, it is bumped to two minimum lots if that stays inside the
    overshoot cap; otherwise the partial is 0 and the whole order runs.
    """
    if equity <= 0 or stop_distance <= 0:
        return 0.0, 0.0, "bad_inputs"
    per_lot = stop_distance * spec.money_per_price_per_lot
    cap_pct = risk_pct * max_overshoot if max_overshoot > 0 else float("inf")
    lots = _floor_step(equity * risk_pct / 100.0 / per_lot, spec.volume_step)
    if lots < spec.volume_min:
        lots = spec.volume_min
    if lots * per_lot / equity * 100.0 > cap_pct + 1e-9:
        return 0.0, 0.0, f"min_lot_overshoot actual={lots * per_lot / equity * 100.0:.2f}% target={risk_pct}%"
    lots = min(lots, spec.volume_max)
    if not 0 < tp1_frac < 1:
        return round(lots, 8), 0.0, None
    two_min = 2 * spec.volume_min
    if lots < two_min and two_min * per_lot / equity * 100.0 <= cap_pct + 1e-9:
        lots = two_min
    partial = max(_floor_step(lots * tp1_frac, spec.volume_step), spec.volume_min)
    if lots - partial < spec.volume_min - 1e-9:
        return round(lots, 8), 0.0, None
    return round(lots, 8), round(partial, 8), None
