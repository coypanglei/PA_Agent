"""PA-native position sizing (course p03 #10, p35, p46).

The course never sizes by volatility percentile. It sizes by *conviction and stop width*:

  p03 #10  a wide stop means a small initial position -- attack and defend from there;
  p35      inside a range the bottom third is where buyers live, the top third where
           sellers live: taking the same size at the wrong third is a skunk stop;
  p46      trade the size you do not care about; do not add in a strong trend.

So the multiplier here is driven by (a) how good the signal bar is, (b) whether the
trade sits on the right side of the range, and (c) how wide the stop is relative to ATR.
"""
from __future__ import annotations

import numpy as np


def pa_risk_mult(feat: dict, side: int, *, enabled: bool = True,
                 min_mult: float = 0.5, max_mult: float = 1.5) -> float:
    """Multiplier for the 1% risk budget, from the signal-bar snapshot only."""
    if not enabled:
        return 1.0
    cp_raw, br_raw = feat.get("close_pos"), feat.get("body_ratio")
    cp = 0.5 if cp_raw is None else float(cp_raw)
    br = 0.5 if br_raw is None else float(br_raw)
    rh = float(feat.get("range_height_atr", 0.0) or 0.0)
    ai = int(feat.get("always_in", 0) or 0)
    # (a) signal bar quality: a bar closing at the extreme with a real body is the
    #     one the course wants; a doji is not.
    side_cp = cp if side == 1 else 1.0 - cp
    quality = 0.5 * min(max(side_cp, 0.0), 1.0) + 0.5 * min(max(br, 0.0), 1.0)
    # (b) with the always-in side is the trend the course says to follow
    align = 1.0 if (ai == 0 or ai == side) else 0.6
    # (c) a very tight range means the trade has no room; a huge one means a wide stop
    room = 1.0
    if rh > 0:
        if rh < 3.0:
            room = 0.7
        elif rh > 8.0:
            room = 0.8
    mult = (0.6 + 0.8 * quality) * align * room
    return float(min(max(mult, min_mult), max_mult))
