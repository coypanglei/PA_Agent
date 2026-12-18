"""Opt-in exit-management experiments (exits.be_confirm_close / time_stop_* / fbt_*).

Backtest only: SimBroker and the Engine call these helpers; the live Mt5Broker does not.
Every switch defaults to off, and then ``eff_exits`` returns the ExitParams object unchanged.
"""
from __future__ import annotations

from pa_engine.config import ExitParams

_CACHE: dict[int, tuple[ExitParams, ExitParams]] = {}


def _special(ex: ExitParams, sig) -> bool:
    return bool(ex.fbt_overrides) and sig.setup in ex.fbt_setups and str(sig.meta.get("regime", "")) in ex.fbt_regimes


def eff_exits(ex: ExitParams, sig) -> ExitParams:
    """ExitParams for this signal: ``fbt_overrides`` applied for failed_breakout in transition, else ``ex`` itself."""
    if not _special(ex, sig):
        return ex
    hit = _CACHE.get(id(ex))
    if hit is None or hit[0] is not ex:
        upd = {k: v for k, v in ex.fbt_overrides.items()}
        bad = [k for k in upd if k not in ExitParams.model_fields or k.startswith("fbt_")]
        if bad:
            raise KeyError(f"exits.fbt_overrides: unknown keys {bad}")
        hit = (ex, ExitParams.model_validate({**ex.model_dump(), **upd, "fbt_overrides": {}}))
        _CACHE[id(ex)] = hit
    return hit[1]


def runner_target(ex: ExitParams, sig) -> float:
    """Runner target: the signal's own tp_remote, re-based on the override when fbt sets tp_remote_r."""
    if _special(ex, sig) and "tp_remote_r" in ex.fbt_overrides:
        return sig.entry + sig.side * float(ex.fbt_overrides["tp_remote_r"]) * abs(sig.entry - sig.stop)
    return sig.tp_remote


def time_stop_due(pos, ex: ExitParams, bars_since_fill: int) -> bool:
    """Close a trade that has not reached time_stop_min_r (MFE, R) within time_stop_bars bars and has no TP1 yet."""
    if ex.time_stop_bars <= 0 or pos.tp1_done or bars_since_fill < ex.time_stop_bars:
        return False
    mfe = pos.side * (pos.best - pos.fill_price) / max(pos.init_risk, 1e-12)
    return mfe < ex.time_stop_min_r


def confirmed_be(pos, ex: ExitParams, close: float) -> float | None:
    """be_confirm_close: once TP1 is done, BE (+offset) is placed only after a bar closes beyond it."""
    if not pos.signal.meta.get("be_pending") or not pos.tp1_done:
        return None
    be = pos.fill_price + pos.side * ex.be_offset_r * pos.init_risk
    if pos.side * (close - be) <= 0:
        return None
    pos.signal.meta.pop("be_pending", None)
    return be if pos.side * (be - pos.sl) > 0 else None
