"""Profit-R tiered ATR multiplier for leg B trail (more profit → looser trail)."""
from __future__ import annotations

from typing import Any, Sequence


def profit_r_multiple(
    *,
    is_buy: bool,
    entry: float,
    stop: float,
    mark_price: float,
) -> float | None:
    """Unrealized profit in multiples of initial risk (|entry − stop|)."""
    risk = abs(float(entry) - float(stop))
    if risk <= 0:
        return None
    if is_buy:
        return (float(mark_price) - float(entry)) / risk
    return (float(entry) - float(mark_price)) / risk


def atr_multiplier_for_profit_r(
    profit_r: float,
    tiers: Sequence[Any],
    *,
    default_multiplier: float,
) -> tuple[float, float]:
    """Return (atr_multiplier, tier_min_r) for the active tier.

    Picks the tier with the largest ``min_profit_r`` such that ``profit_r >= min_profit_r``.
    Tiers with higher profit thresholds use **larger** multipliers (looser trail).
    """
    parsed: list[tuple[float, float]] = []
    for t in tiers:
        try:
            lo = float(getattr(t, "min_profit_r", t.get("min_profit_r") if isinstance(t, dict) else 0))
            mult = float(
                getattr(t, "atr_multiplier", t.get("atr_multiplier") if isinstance(t, dict) else default_multiplier)
            )
        except (TypeError, ValueError, AttributeError):
            continue
        if mult > 0 and lo >= 0:
            parsed.append((lo, mult))
    if not parsed:
        return default_multiplier, 0.0
    parsed.sort(key=lambda x: x[0])
    active_lo, active_mult = parsed[0][0], parsed[0][1]
    for lo, mult in parsed:
        if profit_r + 1e-12 >= lo:
            active_lo, active_mult = lo, mult
        else:
            break
    return active_mult, active_lo
