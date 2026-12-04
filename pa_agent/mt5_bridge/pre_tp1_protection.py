"""Pre-TP1 giveback protection (near-target lock + optional light trail)."""
from __future__ import annotations

from typing import Any

from pa_agent.mt5_bridge.trail_tiers import profit_r_multiple


def sl_price_for_locked_profit_r(
    *,
    is_buy: bool,
    entry: float,
    stop: float,
    lock_r: float,
    buffer: float = 0.0,
) -> float:
    """Stop price that locks ``lock_r`` multiples of initial |entry-stop| risk."""
    risk = abs(float(entry) - float(stop))
    if is_buy:
        return float(entry) + lock_r * risk + buffer
    return float(entry) - lock_r * risk - buffer


def progress_toward_tp1(*, is_buy: bool, entry: float, tp1: float, mark: float) -> float:
    span = abs(float(tp1) - float(entry))
    if span < 1e-12:
        return 0.0
    if is_buy:
        return max(0.0, min(1.0, (float(mark) - float(entry)) / span))
    return max(0.0, min(1.0, (float(entry) - float(mark)) / span))


def remaining_to_tp1_price(*, is_buy: bool, tp1: float, mark: float) -> float:
    if is_buy:
        return max(0.0, float(tp1) - float(mark))
    return max(0.0, float(mark) - float(tp1))


def is_near_tp1(
    *,
    is_buy: bool,
    entry: float,
    tp1: float,
    mfe_mark: float,
    atr: float | None,
    progress_fraction: float,
    near_atr_multiplier: float,
) -> bool:
    if progress_toward_tp1(is_buy=is_buy, entry=entry, tp1=tp1, mark=mfe_mark) >= progress_fraction:
        return True
    if atr is None or atr <= 0:
        return False
    return (
        remaining_to_tp1_price(is_buy=is_buy, tp1=tp1, mark=mfe_mark)
        <= near_atr_multiplier * atr
    )


def combine_pre_tp1_sl_cap(*, is_buy: bool, candidates: list[float]) -> float:
    """Merge caps into the ``floor_sl`` value consumed by swing trail."""
    if not candidates:
        return 0.0
    if is_buy:
        return max(candidates)
    return min(candidates)


def protective_sl_cap(
    *,
    is_buy: bool,
    entry: float,
    stop: float,
    buffer: float,
    near_tp1: bool,
    lock_profit_r: float,
    trail_min_profit_r: float,
    profit_r: float | None,
) -> float:
    """Tightest allowed stop for pre-TP1 swing trail (ratchet only)."""
    caps = [float(stop)]
    if near_tp1 and lock_profit_r > 0:
        caps.append(
            sl_price_for_locked_profit_r(
                is_buy=is_buy,
                entry=entry,
                stop=stop,
                lock_r=lock_profit_r,
                buffer=buffer,
            )
        )
    if profit_r is not None and profit_r + 1e-12 >= trail_min_profit_r:
        if is_buy:
            caps.append(float(entry) + buffer)
        else:
            caps.append(float(entry) - buffer)
    return combine_pre_tp1_sl_cap(is_buy=is_buy, candidates=caps)


def update_mfe_mark(
    *,
    is_buy: bool,
    previous: float | None,
    bid: float,
    ask: float,
) -> float:
    """Track best favorable price since entry (bid for long, ask for short)."""
    mark = float(bid if is_buy else ask)
    if previous is None:
        return mark
    if is_buy:
        return max(previous, mark)
    return min(previous, mark)


def should_tighten_sl(
    *,
    is_buy: bool,
    current_sl: float,
    target_sl: float,
    digits: int,
) -> bool:
    eps = 10 ** (-digits)
    if is_buy:
        return target_sl > current_sl + eps
    return target_sl < current_sl - eps


def pre_tp1_settings(settings: Any) -> dict[str, float | bool]:
    return {
        "enabled": bool(getattr(settings, "pre_tp1_protect_enabled", True)),
        "progress_fraction": float(getattr(settings, "pre_tp1_progress_fraction", 0.80) or 0.80),
        "near_atr_multiplier": float(getattr(settings, "pre_tp1_near_atr", 0.25) or 0.25),
        "lock_profit_r": float(getattr(settings, "pre_tp1_lock_profit_r", 0.3) or 0.3),
        "trail_min_profit_r": float(getattr(settings, "pre_tp1_trail_min_profit_r", 1.0) or 1.0),
        "buffer": float(getattr(settings, "trail_breakeven_buffer_price", 0) or 0),
    }


def profit_r_at_mark(*, is_buy: bool, entry: float, stop: float, bid: float, ask: float) -> float | None:
    mark = float(bid if is_buy else ask)
    return profit_r_multiple(is_buy=is_buy, entry=entry, stop=stop, mark_price=mark)