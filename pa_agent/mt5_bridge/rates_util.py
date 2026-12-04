"""Helpers for MT5 ``copy_rates_from_pos(sym, tf, 0, n)`` arrays.

Ordering contract (verified against ``pa_agent/data/mt5.py``):

* the array is **ascending by time** (oldest first);
* with ``start_pos=0`` the **last element is the still-forming bar**;
* the newest *closed* bar ("K1") is therefore ``rates[-2]``.

All bridge code (execution gate, trailing stops) must go through these helpers
instead of indexing the raw array, so the convention lives in one place.
"""
from __future__ import annotations

from typing import Any


def closed_bars(rates: Any) -> Any:
    """Drop the forming bar. Result is ascending; ``result[-1]`` is K1."""
    if rates is None or len(rates) < 1:
        return []
    return rates[:-1]


def last_closed(rates: Any) -> Any | None:
    """K1: the newest closed bar, or ``None`` when there is none."""
    closed = closed_bars(rates)
    if len(closed) < 1:
        return None
    return closed[-1]


def recent_closed(rates: Any, n: int) -> list[Any]:
    """The newest ``n`` closed bars, ascending (so the last item is K1)."""
    closed = closed_bars(rates)
    if n <= 0 or len(closed) < 1:
        return []
    return list(closed[-n:])


def atr_from_closed(rates: Any, period: int) -> float | None:
    """Simple-average ATR over the last ``period`` true ranges of closed bars."""
    closed = closed_bars(rates)
    if len(closed) < period + 1:
        return None
    trs: list[float] = []
    for i in range(1, len(closed)):
        h = float(closed[i]["high"])
        l = float(closed[i]["low"])
        prev_c = float(closed[i - 1]["close"])
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
    if len(trs) < period:
        return None
    window = trs[-period:]
    return sum(window) / len(window)


def median_range_closed(rates: Any, *, lookback: int = 14) -> float:
    """Median high-low of the newest ``lookback`` closed bars."""
    ranges = [float(b["high"]) - float(b["low"]) for b in recent_closed(rates, lookback)]
    ranges = [x for x in ranges if x > 0]
    if not ranges:
        return 0.0
    ranges.sort()
    return ranges[len(ranges) // 2]
