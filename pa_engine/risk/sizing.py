"""Lot sizing for live orders (backtests work in R and do not need lots)."""
from __future__ import annotations

import math

from pa_engine.data.store import SymbolSpec


def _floor_step(x: float, step: float) -> float:
    return math.floor(x / step + 1e-9) * step


def risk_multiplier(p, sig) -> float:
    """Risk multiplier for one order, shared by the backtest and live brokers.

    Precedence: explicit sig.meta['risk_mult'] (e.g. re-entry) -> risk.always_in_sizing ->
    risk.pa_sizing -> 1.0. A below-floor ATR admission then scales the result by its
    floor_risk_mult. Keeping this in one place is what makes live and backtest identical.
    """
    meta = sig.meta or {}
    mult = float(meta.get("risk_mult", 0.0) or 0.0)
    if mult <= 0.0:
        aicfg = getattr(p.risk, "always_in_sizing", None)
        if aicfg is not None and getattr(aicfg, "enabled", False):
            feats = meta.get("features") or {}
            ai = int(feats.get("always_in", 0) or 0)
            if ai == 0:
                mult = float(aicfg.neutral_mult)
            elif ai == sig.side:
                mult = float(aicfg.with_mult)
            else:
                mult = float(aicfg.against_mult)
    if mult <= 0.0:
        cfg = getattr(p.risk, "pa_sizing", None)
        if cfg is not None and getattr(cfg, "enabled", False):
            from pa_engine.risk.pa_sizing import pa_risk_mult

            feats = meta.get("features") or {}
            if isinstance(feats, dict) and feats:
                mult = pa_risk_mult(feats, sig.side, min_mult=float(cfg.min_mult),
                                    max_mult=float(cfg.max_mult))
            else:
                mult = 1.0
        else:
            mult = 1.0
    floor = float(meta.get("floor_risk_mult", 0.0) or 0.0)
    if floor > 0.0:
        mult *= floor
    return mult if mult > 0 else 1.0


def size_lots(
    spec: SymbolSpec,
    *,
    equity: float,
    risk_pct: float,
    stop_distance: float,
    tp1_frac: float,
    max_overshoot: float,
) -> tuple[float, float, str | None]:
    """Return (total_lots, tp1_partial_lots, reject_reason) for one order.

    ``tp1_partial_lots`` is what the engine closes at TP1. When the size is too
    small to split, it is bumped to two minimum lots if that stays inside the
    overshoot cap; otherwise the partial is 0 and the whole order runs.
    """
    values = (equity, risk_pct, stop_distance, tp1_frac, max_overshoot,
              spec.money_per_price_per_lot, spec.volume_min, spec.volume_step, spec.volume_max)
    if (not all(math.isfinite(x) for x in values) or equity <= 0 or risk_pct <= 0
            or stop_distance <= 0 or spec.money_per_price_per_lot <= 0
            or spec.volume_min <= 0 or spec.volume_step <= 0 or spec.volume_max < spec.volume_min):
        return 0.0, 0.0, "bad_inputs"
    per_lot = stop_distance * spec.money_per_price_per_lot
    cap_pct = risk_pct * max_overshoot if max_overshoot > 0 else float("inf")
    lots = _floor_step(equity * risk_pct / 100.0 / per_lot, spec.volume_step)
    if lots < spec.volume_min:
        lots = spec.volume_min
    if lots * per_lot / equity * 100.0 > cap_pct + 1e-9:
        return 0.0, 0.0, f"min_lot_overshoot actual={lots * per_lot / equity * 100.0:.2f}% target={risk_pct}%"
    lots = min(lots, spec.volume_max)
    if not 0 < tp1_frac < 1:
        return round(lots, 8), 0.0, None
    two_min = 2 * spec.volume_min
    if lots < two_min and two_min * per_lot / equity * 100.0 <= cap_pct + 1e-9:
        lots = two_min
    partial = max(_floor_step(lots * tp1_frac, spec.volume_step), spec.volume_min)
    if lots - partial < spec.volume_min - 1e-9:
        return round(lots, 8), 0.0, None
    return round(lots, 8), round(partial, 8), None
