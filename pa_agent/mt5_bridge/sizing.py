"""Position sizing from stop distance and account risk %."""
from __future__ import annotations

import math
from typing import Any


def normalize_volume(volume: float, symbol_info: Any) -> float:
    step = float(getattr(symbol_info, "volume_step", 0.01) or 0.01)
    vmin = float(getattr(symbol_info, "volume_min", step) or step)
    vmax = float(getattr(symbol_info, "volume_max", volume) or volume)
    if step <= 0:
        step = 0.01
    n = math.floor(volume / step + 1e-12) * step
    n = max(vmin, min(vmax, n))
    return round(n, 8)


def lots_for_risk(
    *,
    symbol_info: Any,
    entry: float,
    stop: float,
    equity: float,
    risk_percent: float,
) -> float | None:
    """Risk ``risk_percent`` of ``equity`` over |entry-stop|."""
    if equity <= 0 or risk_percent <= 0:
        return None
    distance = abs(float(entry) - float(stop))
    if distance <= 0:
        return None
    tick_size = float(getattr(symbol_info, "trade_tick_size", 0) or 0)
    tick_value = float(getattr(symbol_info, "trade_tick_value", 0) or 0)
    if tick_size <= 0 or tick_value <= 0:
        return normalize_volume(float(getattr(symbol_info, "volume_min", 0.01) or 0.01), symbol_info)
    risk_money = equity * (risk_percent / 100.0)
    loss_per_lot = (distance / tick_size) * tick_value
    if loss_per_lot <= 0:
        return None
    raw = risk_money / loss_per_lot
    return normalize_volume(raw, symbol_info)


def split_volume_two_legs(
    total: float,
    leg_a_ratio: float,
    symbol_info: Any,
) -> tuple[float, float] | None:
    """Split *total* into (vol_a, vol_b) respecting min/step; None if both legs invalid."""
    ratio = max(0.0, min(1.0, float(leg_a_ratio)))
    if ratio <= 0 or ratio >= 1:
        return None
    vmin = float(getattr(symbol_info, "volume_min", 0.01) or 0.01)
    total_n = normalize_volume(total, symbol_info)
    if total_n < 2 * vmin - 1e-12:
        return None
    vol_b = normalize_volume(total_n * (1.0 - ratio), symbol_info)
    vol_a = normalize_volume(total_n - vol_b, symbol_info)
    if vol_a < vmin - 1e-12 or vol_b < vmin - 1e-12:
        return None
    if vol_a + vol_b > total_n + 1e-8:
        vol_a = normalize_volume(total_n - vol_b, symbol_info)
    return vol_a, vol_b
