"""Position management: dual-leg B trail, or single-leg TP1 partial + trail."""
from __future__ import annotations

import logging
from typing import Any

from pa_agent.mt5_bridge.plans_store import (
    LEG_COMMENT_A,
    LEG_COMMENT_B,
    LEG_COMMENT_SINGLE,
    OpenTradePlan,
    delete_plan,
    list_plans,
    update_plan,
)
from pa_agent.mt5_bridge.sizing import normalize_volume
from pa_agent.mt5_bridge.execution_audit import log_plan_management
from pa_agent.mt5_bridge.trail_tiers import atr_multiplier_for_profit_r, profit_r_multiple

logger = logging.getLogger(__name__)


def _emit_plan_messages(plan: OpenTradePlan, messages: list[str]) -> None:
    for msg in messages:
        log_plan_management(plan.plan_id, msg, symbol=plan.symbol)


def _mt5():
    import MetaTrader5 as mt5  # type: ignore[import]

    return mt5


def _position_by_ticket(ticket: int | None) -> Any | None:
    if not ticket:
        return None
    mt5 = _mt5()
    pos = mt5.positions_get(ticket=ticket)
    if pos:
        return pos[0]
    return None


def _find_leg(symbol: str, magic: int, comment: str) -> Any | None:
    mt5 = _mt5()
    for p in mt5.positions_get(symbol=symbol) or ():
        if int(p.magic) != magic:
            continue
        if str(p.comment or "").startswith(comment):
            return p
    return None


def _find_pending_leg(symbol: str, magic: int, comment: str) -> Any | None:
    mt5 = _mt5()
    for o in mt5.orders_get(symbol=symbol) or ():
        if int(o.magic) != magic:
            continue
        if str(o.comment or "").startswith(comment):
            return o
    return None


def _pending_order_active(plan: OpenTradePlan, *, comment: str) -> bool:
    """True if plan ticket or PA comment still has an unfilled pending on MT5."""
    mt5 = _mt5()
    if plan.ticket_a:
        orders = mt5.orders_get(ticket=int(plan.ticket_a))
        if orders:
            return True
    return _find_pending_leg(plan.symbol, plan.magic, comment) is not None


def _tp1_partial_ratio(settings: Any) -> float:
    explicit = float(getattr(settings, "tp1_partial_close_ratio", 0) or 0)
    if explicit > 0:
        return explicit
    return float(getattr(settings, "leg_a_volume_ratio", 0.5))


def tp1_reached(plan: OpenTradePlan, *, bid: float, ask: float) -> bool:
    if plan.is_buy:
        return bid >= plan.tp1
    return ask <= plan.tp1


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


def _proposed_trail_sl(
    *,
    is_buy: bool,
    rates: Any,
    swing_bars: int,
    atr_period: int,
    atr_mult: float,
    digits: int,
    current_sl: float,
    floor_sl: float,
) -> float | None:
    if rates is None or len(rates) < swing_bars + 2:
        return None
    closed = rates[1:]
    if len(closed) < swing_bars:
        return None
    window = closed[:swing_bars]
    atr = _atr_from_rates(rates, atr_period)
    if atr is None or atr <= 0:
        return None
    buffer = atr * atr_mult
    if is_buy:
        swing = min(float(b["low"]) for b in window)
        candidate = max(swing - buffer, floor_sl)
        if candidate <= current_sl + 10 ** (-digits):
            return None
        return round(candidate, digits)
    swing = max(float(b["high"]) for b in window)
    candidate = min(swing + buffer, floor_sl)
    if candidate >= current_sl - 10 ** (-digits):
        return None
    return round(candidate, digits)


def _modify_sl(position: Any, new_sl: float, digits: int) -> bool:
    mt5 = _mt5()
    tp = float(position.tp) if position.tp else 0.0
    req = {
        "action": mt5.TRADE_ACTION_SLTP,
        "symbol": position.symbol,
        "position": int(position.ticket),
        "sl": round(new_sl, digits),
        "tp": round(tp, digits) if tp else 0.0,
    }
    res = mt5.order_send(req)
    ok = res is not None and res.retcode == mt5.TRADE_RETCODE_DONE
    if not ok:
        logger.warning("modify SL ticket=%s sl=%s res=%s", position.ticket, new_sl, res)
    return ok


def _partial_close(position: Any, volume: float, *, deviation: int) -> bool:
    mt5 = _mt5()
    tick = mt5.symbol_info_tick(position.symbol)
    if tick is None or volume <= 0:
        return False
    close_type = (
        mt5.ORDER_TYPE_SELL if position.type == mt5.POSITION_TYPE_BUY else mt5.ORDER_TYPE_BUY
    )
    price = tick.bid if close_type == mt5.ORDER_TYPE_SELL else tick.ask
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": position.symbol,
        "volume": volume,
        "type": close_type,
        "position": int(position.ticket),
        "price": price,
        "deviation": deviation,
        "magic": int(position.magic),
        "comment": "PA TP1 partial",
    }
    res = mt5.order_send(req)
    ok = res is not None and res.retcode == mt5.TRADE_RETCODE_DONE
    if not ok:
        logger.warning("partial close ticket=%s vol=%s res=%s", position.ticket, volume, res)
    return ok


def _resolve_trail_atr_mult(plan: OpenTradePlan, settings: Any) -> tuple[float, float | None, float]:
    default_mult = float(getattr(settings, "trail_atr_multiplier", 2.5))
    if not getattr(settings, "trail_profit_tiers_enabled", True):
        return default_mult, None, 0.0
    tiers = getattr(settings, "trail_profit_tiers", None) or []
    if not tiers:
        return default_mult, None, 0.0
    mt5 = _mt5()
    tick = mt5.symbol_info_tick(plan.symbol)
    if tick is None:
        return default_mult, None, 0.0
    mark = float(tick.bid if plan.is_buy else tick.ask)
    pr = profit_r_multiple(is_buy=plan.is_buy, entry=plan.entry, stop=plan.stop, mark_price=mark)
    if pr is None:
        return default_mult, None, 0.0
    mult, tier_lo = atr_multiplier_for_profit_r(pr, tiers, default_multiplier=default_mult)
    return mult, pr, tier_lo


def _trail_position(
    plan: OpenTradePlan,
    position: Any,
    settings: Any,
    digits: int,
) -> str | None:
    mt5 = _mt5()
    rates = mt5.copy_rates_from_pos(plan.symbol, mt5.TIMEFRAME_M15, 0, 60)
    if rates is None or len(rates) < 3:
        return None
    bar_time = int(rates[1]["time"])
    if bar_time <= plan.last_trail_bar_time:
        return None
    current_sl = float(position.sl or plan.stop)
    buf = float(getattr(settings, "trail_breakeven_buffer_price", 0) or 0)
    if plan.is_buy:
        floor = plan.entry + buf if plan.breakeven_applied else plan.stop
    else:
        floor = plan.entry - buf if plan.breakeven_applied else plan.stop
    atr_mult, profit_r, tier_lo = _resolve_trail_atr_mult(plan, settings)
    new_sl = _proposed_trail_sl(
        is_buy=plan.is_buy,
        rates=rates,
        swing_bars=int(getattr(settings, "trail_swing_bars", 5)),
        atr_period=int(getattr(settings, "trail_atr_period", 14)),
        atr_mult=atr_mult,
        digits=digits,
        current_sl=current_sl,
        floor_sl=floor,
    )
    plan.last_trail_bar_time = bar_time
    update_plan(plan)
    if new_sl is None:
        return None
    if _modify_sl(position, new_sl, digits):
        tier_note = ""
        if profit_r is not None:
            tier_note = f" profit_r={profit_r:.2f} tier>={tier_lo:.1f}R atr_mult={atr_mult}"
        return f"plan {plan.plan_id}: trail SL={new_sl}{tier_note}"
    return None


def _apply_breakeven_on_position(
    plan: OpenTradePlan,
    position: Any,
    settings: Any,
    digits: int,
) -> str | None:
    if plan.breakeven_applied or not getattr(settings, "trail_breakeven_after_tp1", True):
        return None
    buf = float(getattr(settings, "trail_breakeven_buffer_price", 0) or 0)
    if plan.is_buy:
        be = plan.entry + buf
        if float(position.sl or 0) >= be - 10 ** (-digits):
            plan.breakeven_applied = True
            update_plan(plan)
            return None
        if _modify_sl(position, be, digits):
            plan.breakeven_applied = True
            update_plan(plan)
            return f"plan {plan.plan_id}: breakeven SL={be}"
    else:
        be = plan.entry - buf
        if float(position.sl or 0) <= be + 10 ** (-digits):
            plan.breakeven_applied = True
            update_plan(plan)
            return None
        if _modify_sl(position, be, digits):
            plan.breakeven_applied = True
            update_plan(plan)
            return f"plan {plan.plan_id}: breakeven SL={be}"
    return None


def _sync_single_ticket(plan: OpenTradePlan) -> OpenTradePlan:
    ps = _find_leg(plan.symbol, plan.magic, LEG_COMMENT_SINGLE)
    if ps is not None:
        plan.ticket_a = int(ps.ticket)
    else:
        pending = _find_pending_leg(plan.symbol, plan.magic, LEG_COMMENT_SINGLE)
        if pending is not None:
            plan.ticket_a = int(pending.ticket)
    plan.ticket_b = None
    return plan


def _process_single_tp1_trail(
    plan: OpenTradePlan,
    settings: Any,
    digits: int,
    *,
    dry_run: bool,
) -> list[str]:
    messages: list[str] = []
    plan = _sync_single_ticket(plan)
    pos = _position_by_ticket(plan.ticket_a)
    if pos is None:
        pos = _find_leg(plan.symbol, plan.magic, LEG_COMMENT_SINGLE)
        if pos is not None:
            plan.ticket_a = int(pos.ticket)
            update_plan(plan)
    if pos is None:
        if _pending_order_active(plan, comment=LEG_COMMENT_SINGLE):
            # #region agent log
            from pa_agent.util.agent_debug_log import agent_debug_log

            agent_debug_log(
                "position_manager.py:_process_single_tp1_trail",
                "pending_order_waiting_fill",
                data={"plan_id": plan.plan_id, "ticket_a": plan.ticket_a},
                hypothesis_id="H6",
                run_id="post-fix",
            )
            # #endregion
            if not dry_run:
                update_plan(plan)
            return messages
        delete_plan(plan.plan_id)
        messages.append(f"plan {plan.plan_id}: position closed — plan removed")
        return messages

    mt5 = _mt5()
    tick = mt5.symbol_info_tick(plan.symbol)
    sym_info = mt5.symbol_info(plan.symbol)
    if tick is None or sym_info is None:
        return messages

    if dry_run:
        messages.append(
            f"plan {plan.plan_id}: would manage PA-S ticket={plan.ticket_a} "
            f"tp1_done={plan.tp1_partial_done}"
        )
        return messages

    if not plan.tp1_partial_done and tp1_reached(plan, bid=float(tick.bid), ask=float(tick.ask)):
        ratio = _tp1_partial_ratio(settings)
        close_raw = float(pos.volume) * ratio
        close_vol = normalize_volume(close_raw, sym_info)
        vmin = float(getattr(sym_info, "volume_min", 0.01) or 0.01)
        if close_vol >= vmin and close_vol < float(pos.volume) - vmin + 1e-12:
            dev = int(getattr(settings, "max_slippage_points", 30))
            if _partial_close(pos, close_vol, deviation=dev):
                plan.tp1_partial_done = True
                update_plan(plan)
                messages.append(
                    f"plan {plan.plan_id}: TP1 partial close vol={close_vol} at tp1={plan.tp1}"
                )
                pos = _position_by_ticket(plan.ticket_a)
        elif close_vol >= float(pos.volume) - 1e-12:
            plan.tp1_partial_done = True
            update_plan(plan)

    if plan.tp1_partial_done and pos is not None:
        msg = _apply_breakeven_on_position(plan, pos, settings, digits)
        if msg:
            messages.append(msg)
        pos = _position_by_ticket(plan.ticket_a)
        if pos is not None:
            msg = _trail_position(plan, pos, settings, digits)
            if msg:
                messages.append(msg)
    return messages


def _sync_dual_tickets(plan: OpenTradePlan) -> OpenTradePlan:
    pa = _find_leg(plan.symbol, plan.magic, LEG_COMMENT_A)
    pb = _find_leg(plan.symbol, plan.magic, LEG_COMMENT_B)
    plan.ticket_a = int(pa.ticket) if pa else None
    plan.ticket_b = int(pb.ticket) if pb else None
    return plan


def _apply_breakeven_dual(plan: OpenTradePlan, settings: Any, digits: int) -> str | None:
    if plan.breakeven_applied:
        return None
    if not getattr(settings, "trail_breakeven_after_tp1", True):
        return None
    if _position_by_ticket(plan.ticket_a) is not None:
        return None
    leg_b = _position_by_ticket(plan.ticket_b)
    if leg_b is None:
        return None
    return _apply_breakeven_on_position(plan, leg_b, settings, digits)


def _process_dual_tp1_trail(
    plan: OpenTradePlan,
    settings: Any,
    digits: int,
    *,
    dry_run: bool,
) -> list[str]:
    messages: list[str] = []
    plan = _sync_dual_tickets(plan)
    if plan.ticket_b is None and plan.ticket_a is None:
        delete_plan(plan.plan_id)
        return messages
    if plan.ticket_b is None:
        delete_plan(plan.plan_id)
        messages.append(f"plan {plan.plan_id}: leg B closed — plan removed")
        return messages
    if dry_run:
        messages.append(
            f"plan {plan.plan_id}: would manage B ticket={plan.ticket_b} "
            f"(A open={plan.ticket_a is not None})"
        )
        return messages
    msg = _apply_breakeven_dual(plan, settings, digits)
    if msg:
        messages.append(msg)
    plan = _sync_dual_tickets(plan)
    leg_b = _position_by_ticket(plan.ticket_b)
    if leg_b is None:
        delete_plan(plan.plan_id)
        return messages
    msg = _trail_position(plan, leg_b, settings, digits)
    if msg:
        messages.append(msg)
    return messages


def process_open_plans(settings: Any, *, dry_run: bool = False) -> list[str]:
    """Breakeven + 15m trail (dual-leg B, or single-leg after TP1 partial)."""
    messages: list[str] = []
    mt5 = _mt5()
    sym_info = mt5.symbol_info(str(getattr(settings, "symbol", "XAUUSD")))
    digits = int(sym_info.digits) if sym_info else 2

    for plan in list_plans():
        batch: list[str] = []
        if plan.plan_mode == "single_tp1_trail":
            batch = _process_single_tp1_trail(plan, settings, digits, dry_run=dry_run)
        else:
            batch = _process_dual_tp1_trail(plan, settings, digits, dry_run=dry_run)
        if batch and not dry_run:
            _emit_plan_messages(plan, batch)
        messages.extend(batch)
    return messages
