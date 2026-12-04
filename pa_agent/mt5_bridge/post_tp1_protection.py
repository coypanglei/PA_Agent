"""Post-TP1 remainder trail: shorter swing lookback + MFE chandelier (tighter than pre-TP1)."""
from __future__ import annotations

from typing import Any

from pa_agent.mt5_bridge.rates_util import atr_from_closed, recent_closed
from pa_agent.mt5_bridge.pre_tp1_protection import (
    combine_pre_tp1_sl_cap,
    sl_price_for_locked_profit_r,
)


def _atr_from_rates(rates: Any, period: int) -> float | None:
    """ATR over closed bars of a raw MT5 array (ascending, last bar = forming)."""
    return atr_from_closed(rates, period)


def post_tp1_settings(settings: Any) -> dict[str, float | bool | int]:
    return {
        "enabled": bool(getattr(settings, "post_tp1_trail_enabled", True)),
        "swing_bars": int(getattr(settings, "post_tp1_swing_bars", 3) or 3),
        "swing_atr_mult": float(getattr(settings, "post_tp1_swing_atr_mult", 1.6) or 1.6),
        "mfe_atr_mult": float(getattr(settings, "post_tp1_mfe_atr_mult", 1.5) or 1.5),
        "min_lock_r": float(getattr(settings, "post_tp1_min_lock_profit_r", 0.3) or 0.3),
        "tp1_lock_r": float(getattr(settings, "post_tp1_lock_profit_r", 0.5) or 0.5),
        "atr_period": int(getattr(settings, "trail_atr_period", 14) or 14),
        "buffer": float(getattr(settings, "trail_breakeven_buffer_price", 0) or 0),
    }


def post_tp1_floor_sl(
    *,
    is_buy: bool,
    entry: float,
    stop: float,
    buffer: float,
    min_lock_r: float,
    tp1_lock_r: float | None = None,
) -> float:
    """Upper/lower bound on proposed SL (breakeven + minimum locked R)."""
    caps: list[float] = []
    if is_buy:
        caps.append(float(entry) + buffer)
    else:
        caps.append(float(entry) - buffer)
    lock_r = max(float(min_lock_r), float(tp1_lock_r or 0.0))
    if lock_r > 0:
        caps.append(
            sl_price_for_locked_profit_r(
                is_buy=is_buy,
                entry=entry,
                stop=stop,
                lock_r=lock_r,
                buffer=buffer,
            )
        )
    return combine_pre_tp1_sl_cap(is_buy=is_buy, candidates=caps)


def _swing_sl_raw(
    *,
    is_buy: bool,
    rates: Any,
    swing_bars: int,
    atr_period: int,
    atr_mult: float,
    floor_sl: float,
) -> float | None:
    if rates is None or len(rates) < swing_bars + 2:
        return None
    window = recent_closed(rates, swing_bars)  # newest closed bars (K1 last)
    if len(window) < swing_bars:
        return None
    atr = _atr_from_rates(rates, atr_period)
    if atr is None or atr <= 0:
        return None
    buffer = atr * atr_mult
    if is_buy:
        swing = min(float(b["low"]) for b in window)
        return max(swing - buffer, floor_sl)
    swing = max(float(b["high"]) for b in window)
    return min(swing + buffer, floor_sl)


def _mfe_sl_raw(
    *,
    is_buy: bool,
    mfe: float,
    atr: float,
    mfe_atr_mult: float,
    floor_sl: float,
) -> float | None:
    if atr <= 0 or mfe_atr_mult <= 0:
        return None
    buf = atr * mfe_atr_mult
    if is_buy:
        return max(float(mfe) - buf, floor_sl)
    return min(float(mfe) + buf, floor_sl)


def propose_post_tp1_sl(
    *,
    is_buy: bool,
    rates: Any,
    mfe: float,
    current_sl: float,
    floor_sl: float,
    digits: int,
    swing_bars: int,
    atr_period: int,
    swing_atr_mult: float,
    mfe_atr_mult: float,
) -> tuple[float | None, dict[str, Any]]:
    """Tighter of swing(3) and MFE+ATR; never loosens vs ``current_sl``."""
    eps = 10 ** (-digits)
    atr = _atr_from_rates(rates, atr_period)
    detail: dict[str, Any] = {
        "atr": atr,
        "swing_bars": swing_bars,
        "swing_atr_mult": swing_atr_mult,
        "mfe_atr_mult": mfe_atr_mult,
        "mfe": mfe,
        "floor_sl": floor_sl,
    }
    candidates: list[float] = []
    swing_sl = _swing_sl_raw(
        is_buy=is_buy,
        rates=rates,
        swing_bars=swing_bars,
        atr_period=atr_period,
        atr_mult=swing_atr_mult,
        floor_sl=floor_sl,
    )
    detail["swing_sl"] = swing_sl
    if swing_sl is not None:
        candidates.append(swing_sl)
    if atr is not None and atr > 0:
        mfe_sl = _mfe_sl_raw(
            is_buy=is_buy,
            mfe=mfe,
            atr=atr,
            mfe_atr_mult=mfe_atr_mult,
            floor_sl=floor_sl,
        )
        detail["mfe_sl"] = mfe_sl
        if mfe_sl is not None:
            candidates.append(mfe_sl)
    if not candidates:
        detail["outcome_reason"] = "no_candidates"
        return None, detail
    if is_buy:
        best = max(candidates)
        if best <= current_sl + eps:
            detail["outcome_reason"] = "no_tighter"
            return None, detail
    else:
        best = min(candidates)
        if best >= current_sl - eps:
            detail["outcome_reason"] = "no_tighter"
            return None, detail
    detail["outcome_reason"] = "apply"
    detail["chosen_sl"] = round(best, digits)
    return round(best, digits), detail