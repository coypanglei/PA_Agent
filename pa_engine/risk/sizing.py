"""Lot sizing for live orders (backtests work in R and do not need lots)."""
from __future__ import annotations

import math

from pa_engine.data.store import SymbolSpec


def _floor_step(x: float, step: float) -> float:
    return math.floor(x / step + 1e-9) * step


def split_lots(
    spec: SymbolSpec,
    *,
    equity: float,
    risk_pct: float,
    stop_distance: float,
    tp1_frac: float,
    max_overshoot: float,
) -> tuple[list[float], str | None]:
    """Return ([tp1_leg, runner_leg] lots, reject_reason). A leg may be dropped when
    the size is too small to split; the remaining single leg keeps the runner role."""
    if equity <= 0 or stop_distance <= 0:
        return [], "bad_inputs"
    per_lot = stop_distance * spec.money_per_price_per_lot
    target_money = equity * risk_pct / 100.0
    lots = _floor_step(target_money / per_lot, spec.volume_step)
    if lots < spec.volume_min:
        lots = spec.volume_min
    actual_pct = lots * per_lot / equity * 100.0
    if max_overshoot > 0 and actual_pct > risk_pct * max_overshoot + 1e-9:
        return [], f"min_lot_overshoot actual={actual_pct:.2f}% target={risk_pct}%"
    lots = min(lots, spec.volume_max)
    leg1 = _floor_step(lots * tp1_frac, spec.volume_step)
    leg2 = round(lots - leg1, 8)
    if tp1_frac <= 0 or leg1 < spec.volume_min or leg2 < spec.volume_min:
        return [0.0, round(lots, 8)], None
    return [round(leg1, 8), leg2], None
