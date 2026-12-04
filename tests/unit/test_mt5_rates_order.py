"""MT5 ``copy_rates_from_pos(..., 0, n)`` is ascending and its last bar is still forming.

Regression: the gate used ``rates[1]`` as K1, which is the 2nd-OLDEST bar of the array.
"""
from __future__ import annotations

import numpy as np

from pa_agent.mt5_bridge.post_tp1_protection import propose_post_tp1_sl
from pa_agent.mt5_bridge.position_manager import _proposed_trail_sl
from pa_agent.mt5_bridge.rates_util import (
    atr_from_closed,
    closed_bars,
    last_closed,
    median_range_closed,
    recent_closed,
)

_DTYPE = [
    ("time", "<i8"),
    ("open", "<f8"),
    ("high", "<f8"),
    ("low", "<f8"),
    ("close", "<f8"),
    ("tick_volume", "<u8"),
    ("spread", "<i4"),
    ("real_volume", "<u8"),
]


def mt5_rates(highs: list[float], lows: list[float], closes: list[float]) -> np.ndarray:
    """Build an array exactly like MT5: oldest first, last element = forming bar."""
    base_t = 1_700_000_000
    rows = [
        (base_t + i * 900, closes[max(0, i - 1)], highs[i], lows[i], closes[i], 100, 1, 0)
        for i in range(len(highs))
    ]
    return np.array(rows, dtype=_DTYPE)


def test_last_closed_is_second_to_last_element():
    n = 19
    rates = mt5_rates([100 + i for i in range(n)], [99 + i for i in range(n)], [100 + i for i in range(n)])
    k1 = last_closed(rates)
    assert int(k1["time"]) == int(rates[-2]["time"])
    assert float(k1["close"]) == 100 + (n - 2)
    assert len(closed_bars(rates)) == n - 1


def test_recent_closed_excludes_forming_and_ends_with_k1():
    n = 30
    rates = mt5_rates([float(i) + 1 for i in range(n)], [float(i) for i in range(n)], [float(i) for i in range(n)])
    window = recent_closed(rates, 3)
    assert [int(b["time"]) for b in window] == [int(rates[-4]["time"]), int(rates[-3]["time"]), int(rates[-2]["time"])]


def test_atr_ignores_forming_bar():
    n = 20
    highs = [10.0] * n
    lows = [9.0] * n
    closes = [9.5] * n
    # make the forming bar absurdly wide; ATR must not see it
    highs[-1] = 1000.0
    rates = mt5_rates(highs, lows, closes)
    assert abs(atr_from_closed(rates, 14) - 1.0) < 1e-9


def test_median_range_uses_newest_closed_bars_not_oldest():
    n = 40
    highs = [10.0] * n
    lows = [0.0] * n  # old bars: range 10
    for i in range(n - 15, n - 1):  # newest 14 closed bars: range 2
        highs[i] = 2.0
        lows[i] = 0.0
    rates = mt5_rates(highs, lows, [1.0] * n)
    assert median_range_closed(rates) == 2.0


def test_swing_trail_for_short_uses_newest_bars():
    # Old bars far above price; newest closed bars are what the swing must see.
    n = 60
    highs = [4000.0] * (n - 8) + [3705.0, 3704.0, 3703.0, 3702.0, 3701.0, 3700.0, 3699.0, 3698.0]
    lows = [h - 5 for h in highs]
    closes = [h - 2 for h in highs]
    rates = mt5_rates(highs, lows, closes)
    sl = _proposed_trail_sl(
        is_buy=False,
        rates=rates,
        swing_bars=3,
        atr_period=14,
        atr_mult=1.0,
        digits=2,
        current_sl=3800.0,
        floor_sl=3900.0,
    )
    assert sl is not None
    # swing high of the newest 3 CLOSED bars = 3700 (bar -2,-3,-4 -> 3699? see below), plus ~ATR buffer;
    # crucially it must be near 3700, nowhere near the stale 4000 bars.
    assert sl < 3750.0


def test_post_tp1_swing_uses_newest_bars():
    n = 60
    highs = [4000.0] * (n - 8) + [3705.0, 3704.0, 3703.0, 3702.0, 3701.0, 3700.0, 3699.0, 3698.0]
    lows = [h - 5 for h in highs]
    closes = [h - 2 for h in highs]
    rates = mt5_rates(highs, lows, closes)
    new_sl, detail = propose_post_tp1_sl(
        is_buy=False,
        rates=rates,
        mfe=3690.0,
        current_sl=3800.0,
        floor_sl=3900.0,
        digits=2,
        swing_bars=3,
        atr_period=14,
        swing_atr_mult=1.0,
        mfe_atr_mult=1.5,
    )
    assert detail["swing_sl"] is not None
    assert detail["swing_sl"] < 3750.0
    assert new_sl is not None and new_sl < 3750.0
