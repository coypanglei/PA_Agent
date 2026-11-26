"""Rescale stop for a target reward:risk while keeping entry and TP1."""
from __future__ import annotations

import math
from typing import Any

from pa_agent.util.trade_metrics import compute_risk_reward, is_long_direction


def rescale_stop_for_target_rr(
    entry: float,
    take_profit: float,
    stop_loss: float,
    direction: Any,
    target_rr: float,
    *,
    tick: float = 0.001,
) -> float | None:
    """Keep entry & TP1, move stop so reward/risk ≈ ``target_rr``.

    Long: stop below entry; short: stop above entry. Returns None if invalid.
    """
    if target_rr <= 0:
        return None
    rr = compute_risk_reward(entry, take_profit, stop_loss, direction)
    if rr is None:
        return None
    reward = float(rr["reward"])
    if reward <= 0:
        return None
    risk = reward / float(target_rr)
    long = is_long_direction(direction)
    if long is True:
        ideal = entry - risk
        if ideal >= entry:
            return None
        if tick > 0:
            ideal = math.floor(ideal / tick + 1e-12) * tick
        if ideal >= entry or (entry - ideal) <= 0:
            return None
        return ideal
    if long is False:
        ideal = entry + risk
        if ideal <= entry:
            return None
        if tick > 0:
            ideal = math.ceil(ideal / tick - 1e-12) * tick
        if ideal <= entry or (ideal - entry) <= 0:
            return None
        return ideal
    return None
