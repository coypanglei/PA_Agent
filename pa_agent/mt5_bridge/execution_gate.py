"""Pre-execution rule gate: MT5 tick + last closed 15m bar (no LLM)."""
from __future__ import annotations

import copy
import logging
from dataclasses import dataclass
from typing import Any, Literal

from pa_agent.util.trade_metrics import (
    _parse_win_rate,
    compute_risk_reward,
    is_long_direction,
    min_risk_reward_ratio,
    passes_trader_equation,
)

logger = logging.getLogger(__name__)

GateCrossedAction = Literal["skip", "market"]


@dataclass(frozen=True)
class GateContext:
    bid: float
    ask: float
    k1_high: float
    k1_low: float
    k1_close: float
    atr: float
    tick: float


@dataclass
class GateResult:
    allowed: bool
    message: str
    decision: dict[str, Any]
    reason_code: str = ""
    context: dict[str, Any] | None = None


def _ctx_dict(ctx: GateContext) -> dict[str, Any]:
    return {
        "bid": ctx.bid,
        "ask": ctx.ask,
        "k1_high": ctx.k1_high,
        "k1_low": ctx.k1_low,
        "k1_close": ctx.k1_close,
        "atr": ctx.atr,
        "tick": ctx.tick,
    }


def _gate(
    allowed: bool,
    message: str,
    dec: dict[str, Any],
    reason_code: str,
    ctx: GateContext | None = None,
) -> GateResult:
    return GateResult(
        allowed=allowed,
        message=message,
        decision=dec,
        reason_code=reason_code,
        context=_ctx_dict(ctx) if ctx is not None else None,
    )


def _atr_from_rates(rates: Any, period: int) -> float | None:
    if rates is None or len(rates) < period + 2:
        return None
    trs: list[float] = []
    for i in range(1, len(rates)):
        h = float(rates[i]["high"])
        l = float(rates[i]["low"])
        prev_c = float(rates[i - 1]["close"])
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
    if len(trs) < period:
        return None
    window = trs[-period:]
    return sum(window) / len(window)


def _tick_size(symbol_info: Any) -> float:
    t = float(getattr(symbol_info, "trade_tick_size", 0) or 0)
    if t > 0:
        return t
    point = float(getattr(symbol_info, "point", 0) or 0)
    return point if point > 0 else 0.01


def _read_gate_context_once(symbol: str, *, atr_period: int) -> tuple[GateContext | None, str]:
    import MetaTrader5 as mt5  # type: ignore[import]

    sym = (symbol or "").strip()
    if not mt5.symbol_select(sym, True):
        return None, f"symbol_select failed {mt5.last_error()}"
    tick = mt5.symbol_info_tick(sym)
    info = mt5.symbol_info(sym)
    if tick is None or info is None:
        return None, f"tick/symbol missing {mt5.last_error()}"
    need = atr_period + 5
    rates = mt5.copy_rates_from_pos(sym, mt5.TIMEFRAME_M15, 0, need)
    if rates is None or len(rates) < 3:
        n = 0 if rates is None else len(rates)
        return None, f"15m rates missing n={n} {mt5.last_error()}"
    k1 = rates[1]
    atr = _atr_from_rates(rates, atr_period) or 0.0
    return (
        GateContext(
            bid=float(tick.bid),
            ask=float(tick.ask),
            k1_high=float(k1["high"]),
            k1_low=float(k1["low"]),
            k1_close=float(k1["close"]),
            atr=atr,
            tick=_tick_size(info),
        ),
        "",
    )


def build_gate_context(
    symbol: str,
    *,
    atr_period: int = 14,
    link: Any | None = None,
    attempts: int = 3,
) -> tuple[GateContext | None, str]:
    """Read tick + last closed 15m bar. Empty detail means success."""
    last_detail = "unknown"
    tries = max(1, int(attempts))
    for attempt in range(tries):
        if link is not None:
            link.ensure(force_reinit=attempt > 0)
        ctx, detail = _read_gate_context_once(symbol, atr_period=atr_period)
        if ctx is not None:
            return ctx, ""
        last_detail = detail or last_detail
        logger.warning("build_gate_context attempt %s/%s failed: %s", attempt + 1, tries, last_detail)
    return None, last_detail


def evaluate_execution_gate(
    decision: dict[str, Any],
    ctx: GateContext,
    *,
    mt5_settings: Any,
    risk_settings: Any = None,
) -> GateResult:
    """Return possibly modified decision (e.g. limit → market)."""
    dec = copy.deepcopy(decision)
    ot = str(dec.get("order_type") or "").strip()
    long = is_long_direction(dec.get("order_direction"))
    if long is None:
        return _gate(False, "gate: unknown order_direction", dec, "gate_unknown_direction", ctx)

    try:
        entry = float(dec.get("entry_price"))
        sl = float(dec.get("stop_loss_price"))
        tp = float(dec.get("take_profit_price"))
    except (TypeError, ValueError):
        return _gate(False, "gate: invalid entry/sl/tp", dec, "gate_invalid_prices", ctx)

    t = ctx.tick
    crossed_action: GateCrossedAction = str(
        getattr(mt5_settings, "gate_crossed_limit_action", "skip") or "skip"
    )  # type: ignore[assignment]
    if crossed_action not in ("skip", "market"):
        crossed_action = "skip"

    max_dev_atr = float(getattr(mt5_settings, "gate_max_entry_deviation_atr", 0) or 0)
    atr = ctx.atr if ctx.atr > 0 else 1.0

    resting_buy_limit = ot == "限价单" and long is True and entry < ctx.ask - t
    resting_sell_limit = ot == "限价单" and long is False and entry > ctx.bid + t

    if getattr(mt5_settings, "gate_check_k1_stop", True):
        if long is True:
            if resting_buy_limit:
                if ctx.ask <= sl + t:
                    return _gate(
                        False,
                        f"gate: ask {ctx.ask} at/below stop {sl} (resting buy limit)",
                        dec,
                        "gate_k1_stop_invalidated",
                        ctx,
                    )
            elif ctx.k1_low <= sl + t:
                return _gate(
                    False,
                    f"gate: K1 low {ctx.k1_low} at/below stop {sl}",
                    dec,
                    "gate_k1_stop_invalidated",
                    ctx,
                )
        elif long is False:
            if resting_sell_limit:
                if ctx.bid >= sl - t:
                    return _gate(
                        False,
                        f"gate: bid {ctx.bid} at/above stop {sl} (resting sell limit)",
                        dec,
                        "gate_k1_stop_invalidated",
                        ctx,
                    )
            elif ctx.k1_high >= sl - t:
                return _gate(
                    False,
                    f"gate: K1 high {ctx.k1_high} at/above stop {sl}",
                    dec,
                    "gate_k1_stop_invalidated",
                    ctx,
                )

    mark = ctx.ask if long else ctx.bid
    exec_entry = entry

    if ot == "限价单":
        if long is True:
            # Buy limit below ask: wait for dip — K1 wick through entry is not "too late".
            if resting_buy_limit:
                crossed = ctx.ask <= entry + t
            else:
                crossed = ctx.k1_low <= entry + t or ctx.ask <= entry + t
            dev = ctx.ask - entry
            # Resting buy limit (entry still below ask): wide distance is the pullback, not staleness.
            if max_dev_atr > 0 and not resting_buy_limit and dev > max_dev_atr * atr:
                return _gate(
                    False,
                    f"gate: entry dev {dev:.2f} > {max_dev_atr}×ATR({atr:.2f})",
                    dec,
                    "gate_entry_deviation",
                    ctx,
                )
        else:
            # Sell limit above bid: wait for a bounce — a K1 wick through entry is not "too late".
            if resting_sell_limit:
                crossed = ctx.bid >= entry - t
            else:
                crossed = ctx.k1_high >= entry - t or ctx.bid >= entry - t
            dev = entry - ctx.bid
            # Sell limit above bid: waiting for rebound — do not treat wide dev as stale.
            if max_dev_atr > 0 and not resting_sell_limit and dev > max_dev_atr * atr:
                return _gate(
                    False,
                    f"gate: entry dev {dev:.2f} > {max_dev_atr}×ATR({atr:.2f})",
                    dec,
                    "gate_entry_deviation",
                    ctx,
                )

        if crossed:
            if crossed_action == "market":
                dec["order_type"] = "市价单"
                dec["entry_price"] = mark
                exec_entry = mark
                ot = "市价单"
                logger.info("gate: limit crossed → market at %s", mark)
            else:
                return _gate(
                    False,
                    f"gate: limit entry {entry} crossed (bid/ask={ctx.bid}/{ctx.ask})",
                    dec,
                    "gate_limit_crossed",
                    ctx,
                )

    elif ot in ("市价单", "突破单"):
        exec_entry = mark
        dec["entry_price"] = mark

    # RR + trader equation at execution entry
    if getattr(mt5_settings, "gate_check_rr", True):
        rr = compute_risk_reward(exec_entry, tp, sl, dec.get("order_direction"))
        if rr is None:
            return _gate(False, "gate: invalid geometry at exec price", dec, "gate_invalid_geometry", ctx)
        min_rr = min_risk_reward_ratio(risk_settings=risk_settings)
        if float(rr["ratio"]) < min_rr - 1e-9:
            return _gate(
                False,
                f"gate: RR {rr['ratio_text']} < min {min_rr:.2f} at exec entry {exec_entry}",
                dec,
                "gate_rr_below_min",
                ctx,
            )
        if getattr(mt5_settings, "gate_check_trader_equation", True):
            win = _parse_win_rate(dec.get("estimated_win_rate"))
            if win is None:
                return _gate(
                    False,
                    "gate: missing estimated_win_rate for equation",
                    dec,
                    "gate_missing_win_rate",
                    ctx,
                )
            if not passes_trader_equation(win, float(rr["risk"]), float(rr["reward"])):
                return _gate(
                    False,
                    f"gate: trader equation fails at {win:.0f}% exec entry {exec_entry}",
                    dec,
                    "gate_trader_equation",
                    ctx,
                )

    return _gate(True, f"gate: ok exec_entry={exec_entry}", dec, "gate_ok", ctx)


def apply_execution_gate(
    decision: dict[str, Any],
    *,
    mt5_settings: Any,
    risk_settings: Any = None,
    symbol: str | None = None,
    session: Any | None = None,
) -> GateResult:
    if not getattr(mt5_settings, "execution_gate_enabled", True):
        return _gate(True, "gate: disabled", copy.deepcopy(decision), "gate_disabled")

    sym = symbol or str(getattr(mt5_settings, "symbol", "XAUUSD") or "XAUUSD")
    period = int(getattr(mt5_settings, "gate_atr_period", 14) or 14)
    link = getattr(session, "_link", None) if session is not None else None
    ctx, detail = build_gate_context(sym, atr_period=period, link=link)
    if ctx is None:
        # #region agent log
        from pa_agent.util.agent_debug_log import agent_debug_log

        agent_debug_log(
            "execution_gate.py:apply_execution_gate",
            "gate_context_unavailable",
            data={"symbol": sym, "detail": detail},
            hypothesis_id="H2",
        )
        # #endregion
        return _gate(
            False,
            f"gate: MT5 tick/15m rates unavailable ({detail})",
            copy.deepcopy(decision),
            "gate_context_unavailable",
        )
    result = evaluate_execution_gate(decision, ctx, mt5_settings=mt5_settings, risk_settings=risk_settings)
    if not result.allowed:
        # #region agent log
        from pa_agent.util.agent_debug_log import agent_debug_log

        agent_debug_log(
            "execution_gate.py:evaluate_execution_gate",
            "gate_reject",
            data={
                "reason_code": result.reason_code,
                "message": result.message,
                "order_type": decision.get("order_type"),
                "decision_id": decision.get("decision_id"),
            },
            hypothesis_id="H2",
        )
        # #endregion
    return result
