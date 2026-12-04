from __future__ import annotations

import numpy as np

from pa_agent.mt5_bridge.post_tp1_protection import (
    post_tp1_floor_sl,
    propose_post_tp1_sl,
)


def _synthetic_rates(*, highs: list[float], lows: list[float], closes: list[float]) -> np.ndarray:
    n = len(highs)
    rows = []
    base_t = 1_700_000_000
    for i in range(n):
        rows.append(
            (
                base_t + i * 900,
                float(op) if (op := closes[max(0, i - 1)]) else closes[0],
                highs[i],
                lows[i],
                closes[i],
                100,
                i,
                0,
            )
        )
    dtype = [
        ("time", "<i8"),
        ("open", "<f8"),
        ("high", "<f8"),
        ("low", "<f8"),
        ("close", "<f8"),
        ("tick_volume", "<u8"),
        ("spread", "<i4"),
        ("real_volume", "<u8"),
    ]
    arr = np.array(rows, dtype=dtype)
    # MT5 order: ascending by time, last element = still-forming bar. Append a dummy one.
    # The inputs are given newest-first in these tests, so reverse them to ascending first.
    arr = arr[::-1].copy()
    arr["time"] = np.arange(len(arr), dtype="<i8") * 900 + base_t
    forming = arr[-1].copy()
    forming["time"] = int(forming["time"]) + 900
    return np.concatenate([arr, [forming]])


def test_post_tp1_floor_sell_locks_min_r():
    floor = post_tp1_floor_sl(
        is_buy=False,
        entry=100.0,
        stop=110.0,
        buffer=0.0,
        min_lock_r=0.3,
    )
    assert floor == 97.0


def test_post_tp1_mfe_trail_tightens_short_below_current_sl():
    # Last 3 closed bars: highs 3700 area; mfe at 3645; need 14+ bars for ATR
    base_hi = 3680.0
    highs = [base_hi - i * 2 for i in range(20)]
    lows = [h - 5 for h in highs]
    closes = [h - 2 for h in highs]
    rates = _synthetic_rates(highs=highs, lows=lows, closes=closes)
    floor = post_tp1_floor_sl(
        is_buy=False,
        entry=3665.8,
        stop=3678.1,
        buffer=0.0,
        min_lock_r=0.3,
    )
    new_sl, detail = propose_post_tp1_sl(
        is_buy=False,
        rates=rates,
        mfe=3645.11,
        current_sl=3662.11,
        floor_sl=floor,
        digits=2,
        swing_bars=3,
        atr_period=14,
        swing_atr_mult=1.6,
        mfe_atr_mult=1.5,
    )
    assert detail.get("mfe_sl") is not None
    assert new_sl is not None
    assert new_sl < 3662.11


def test_post_tp1_does_not_loosen_short():
    highs = [3703.3] * 20
    lows = [3690.0] * 20
    closes = [3695.0] * 20
    rates = _synthetic_rates(highs=highs, lows=lows, closes=closes)
    floor = 3665.8
    new_sl, _ = propose_post_tp1_sl(
        is_buy=False,
        rates=rates,
        mfe=3650.0,
        current_sl=3660.0,
        floor_sl=floor,
        digits=2,
        swing_bars=3,
        atr_period=14,
        swing_atr_mult=1.6,
        mfe_atr_mult=1.5,
    )
    assert new_sl is None or new_sl < 3660.0