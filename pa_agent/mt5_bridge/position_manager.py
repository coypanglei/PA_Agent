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
from pa_agent.mt5_bridge.rates_util import atr_from_closed, last_closed, recent_closed
from pa_agent.mt5_bridge.sizing import normalize_volume
from pa_agent.mt5_bridge.execution_audit import log_plan_management, log_trail_sl_eval
from pa_agent.mt5_bridge.pre_tp1_protection import (
    is_near_tp1,
    pre_tp1_settings,
    profit_r_at_mark,
    protective_sl_cap,
    should_tighten_sl,
    sl_price_for_locked_profit_r,
    update_mfe_mark,
)
from pa_agent.mt5_bridge.post_tp1_protection import (
    post_tp1_floor_sl,
    post_tp1_settings,
    propose_post_tp1_sl,
)
from pa_agent.mt5_bridge.trail_tiers import atr_multiplier_for_profit_r, profit_r_multiple

logger = logging.getLogger(__name__)


def _emit_plan_messages(plan: OpenTradePlan, messages: list[str]) -> None:
    prefix = ""
    if plan.lane_label:
        prefix = f"[{plan.lane_label}] "
    elif plan.lane_id:
        prefix = f"[{plan.lane_id}] "
    for msg in messages:
        log_plan_management(plan.plan_id, f"{prefix}{msg}", symbol=plan.symbol)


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
    entry = float(plan.entry)
    tp1 = float(plan.tp1)
    if plan.is_buy:
        if tp1 <= entry:
            return False
        return bid >= tp1
    if tp1 >= entry:
        return False
    return ask <= tp1


def _atr_from_rates(rates: Any, period: int) -> float | None:
    """ATR over closed bars of a raw MT5 array (ascending, last bar = forming)."""
    return atr_from_closed(rates, period)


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
    window = recent_closed(rates, swing_bars)  # newest closed bars (K1 last)
    if len(window) < swing_bars:
        return None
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


def _resolve_filling(sym_info: Any) -> int:
    mt5 = _mt5()
    filling = mt5.ORDER_FILLING_IOC
    if sym_info is not None and hasattr(sym_info, "filling_mode"):
        _FILL_FOK, _FILL_IOC = 1, 2
        fm = int(sym_info.filling_mode)
        if fm & _FILL_FOK:
            filling = mt5.ORDER_FILLING_FOK
        elif fm & _FILL_IOC:
            filling = mt5.ORDER_FILLING_IOC
    return int(filling)


def _partial_close(position: Any, volume: float, *, deviation: int) -> bool:
    mt5 = _mt5()
    tick = mt5.symbol_info_tick(position.symbol)
    sym_info = mt5.symbol_info(position.symbol)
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
        "type_filling": _resolve_filling(sym_info),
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
    *,
    floor_override: float | None = None,
    last_bar_field: str = "last_trail_bar_time",
) -> str | None:
    mt5 = _mt5()
    rates = mt5.copy_rates_from_pos(plan.symbol, mt5.TIMEFRAME_M15, 0, 60)
    k1 = last_closed(rates)
    if rates is None or len(rates) < 3 or k1 is None:
        return None
    bar_time = int(k1["time"])  # newest *closed* bar; changes exactly once per bar
    last_bar = int(getattr(plan, last_bar_field, 0) or 0)
    if bar_time <= last_bar:
        return None
    current_sl = float(position.sl or plan.stop)
    buf = float(getattr(settings, "trail_breakeven_buffer_price", 0) or 0)
    if floor_override is not None:
        floor = float(floor_override)
    elif plan.is_buy:
        floor = plan.entry + buf if plan.breakeven_applied else plan.stop
    else:
        floor = plan.entry - buf if plan.breakeven_applied else plan.stop
    phase = "pre_tp1" if last_bar_field == "last_pre_tp1_trail_bar_time" else "post_tp1"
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
    setattr(plan, last_bar_field, bar_time)
    update_plan(plan)
    ticket = int(position.ticket) if getattr(position, "ticket", None) else plan.ticket_a

    def _audit_trail(outcome: str, *, ok: bool | None = None) -> None:
        try:
            log_trail_sl_eval(
                plan.plan_id,
                symbol=plan.symbol,
                phase=phase,
                bar_time=bar_time,
                current_sl=current_sl,
                floor_sl=floor,
                proposed_sl=new_sl,
                profit_r=profit_r,
                atr_mult=atr_mult,
                tier_lo=tier_lo,
                outcome=outcome,
                ticket=ticket,
                ok=ok,
            )
        except Exception:
            pass

    if new_sl is None:
        _audit_trail("no_tighter", ok=False)
        return None
    if _modify_sl(position, new_sl, digits):
        _audit_trail("applied", ok=True)
        tier_note = ""
        if profit_r is not None:
            tier_note = f" profit_r={profit_r:.2f} tier>={tier_lo:.1f}R atr_mult={atr_mult}"
        prefix = "pre-TP1 trail" if last_bar_field == "last_pre_tp1_trail_bar_time" else "trail"
        return f"plan {plan.plan_id}: {prefix} SL={new_sl}{tier_note}"
    _audit_trail("modify_failed", ok=False)
    return None


def _trail_position_post_tp1(
    plan: OpenTradePlan,
    position: Any,
    settings: Any,
    digits: int,
    *,
    mfe: float,
    bid: float,
    ask: float,
) -> str | None:
    cfg = post_tp1_settings(settings)
    if not cfg["enabled"]:
        return _trail_position(plan, position, settings, digits)

    mt5 = _mt5()
    rates = mt5.copy_rates_from_pos(plan.symbol, mt5.TIMEFRAME_M15, 0, 60)
    k1 = last_closed(rates)
    if rates is None or len(rates) < 3 or k1 is None:
        return None
    bar_time = int(k1["time"])  # newest *closed* bar; changes exactly once per bar
    last_bar = int(plan.last_trail_bar_time or 0)
    if bar_time <= last_bar:
        return None
    current_sl = float(position.sl or plan.stop)
    floor = post_tp1_floor_sl(
        is_buy=plan.is_buy,
        entry=plan.entry,
        stop=plan.stop,
        buffer=float(cfg["buffer"]),
        min_lock_r=float(cfg["min_lock_r"]),
        tp1_lock_r=float(cfg.get("tp1_lock_r", 0) or 0),
    )
    new_sl, detail = propose_post_tp1_sl(
        is_buy=plan.is_buy,
        rates=rates,
        mfe=mfe,
        current_sl=current_sl,
        floor_sl=floor,
        digits=digits,
        swing_bars=int(cfg["swing_bars"]),
        atr_period=int(cfg["atr_period"]),
        swing_atr_mult=float(cfg["swing_atr_mult"]),
        mfe_atr_mult=float(cfg["mfe_atr_mult"]),
    )
    plan.last_trail_bar_time = bar_time
    update_plan(plan)
    ticket = int(position.ticket) if getattr(position, "ticket", None) else plan.ticket_a
    profit_r = profit_r_at_mark(
        is_buy=plan.is_buy,
        entry=plan.entry,
        stop=plan.stop,
        bid=bid,
        ask=ask,
    )
    outcome = str(detail.get("outcome_reason") or ("apply" if new_sl else "no_tighter"))

    def _audit_trail(out: str, *, ok: bool | None = None) -> None:
        try:
            log_trail_sl_eval(
                plan.plan_id,
                symbol=plan.symbol,
                phase="post_tp1_v1",
                bar_time=bar_time,
                current_sl=current_sl,
                floor_sl=floor,
                proposed_sl=new_sl,
                profit_r=profit_r,
                atr_mult=float(cfg["swing_atr_mult"]),
                tier_lo=None,
                outcome=out,
                ticket=ticket,
                ok=ok,
                trail_detail=detail,
            )
        except Exception:
            pass

    if new_sl is None:
        _audit_trail(outcome if outcome != "apply" else "no_tighter", ok=False)
        return None
    if _modify_sl(position, new_sl, digits):
        _audit_trail("applied", ok=True)
        parts = [f"swing={detail.get('swing_sl')}", f"mfe={detail.get('mfe_sl')}"]
        pr_note = f" profit_r={profit_r:.2f}" if profit_r is not None else ""
        return f"plan {plan.plan_id}: post-TP1 trail SL={new_sl} ({' '.join(parts)}){pr_note}"
    _audit_trail("modify_failed", ok=False)
    return None


def _process_pre_tp1_protection(
    plan: OpenTradePlan,
    position: Any,
    settings: Any,
    digits: int,
    *,
    bid: float,
    ask: float,
) -> list[str]:
    """Near-TP1 profit lock and optional light trail before tp1_partial_done."""
    cfg = pre_tp1_settings(settings)
    if not cfg["enabled"] or plan.tp1_partial_done:
        return []

    plan.mfe_mark_price = update_mfe_mark(
        is_buy=plan.is_buy,
        previous=plan.mfe_mark_price,
        bid=bid,
        ask=ask,
    )
    update_plan(plan)

    mt5 = _mt5()
    rates = mt5.copy_rates_from_pos(plan.symbol, mt5.TIMEFRAME_M15, 0, 60)
    atr = _atr_from_rates(rates, int(getattr(settings, "trail_atr_period", 14)))

    mfe = float(plan.mfe_mark_price if plan.mfe_mark_price is not None else (bid if plan.is_buy else ask))
    near = is_near_tp1(
        is_buy=plan.is_buy,
        entry=plan.entry,
        tp1=plan.tp1,
        mfe_mark=mfe,
        atr=atr,
        progress_fraction=float(cfg["progress_fraction"]),
        near_atr_multiplier=float(cfg["near_atr_multiplier"]),
    )
    profit_r = profit_r_at_mark(
        is_buy=plan.is_buy,
        entry=plan.entry,
        stop=plan.stop,
        bid=bid,
        ask=ask,
    )
    messages: list[str] = []

    if near and float(cfg["lock_profit_r"]) > 0:
        lock_sl = sl_price_for_locked_profit_r(
            is_buy=plan.is_buy,
            entry=plan.entry,
            stop=plan.stop,
            lock_r=float(cfg["lock_profit_r"]),
            buffer=float(cfg["buffer"]),
        )
        current_sl = float(position.sl or plan.stop)
        if should_tighten_sl(
            is_buy=plan.is_buy,
            current_sl=current_sl,
            target_sl=lock_sl,
            digits=digits,
        ):
            if _modify_sl(position, lock_sl, digits):
                messages.append(
                    f"plan {plan.plan_id}: pre-TP1 lock +{cfg['lock_profit_r']:.1f}R "
                    f"SL={lock_sl} (near TP1)"
                )
                position = _position_by_ticket(plan.ticket_a) or position

    trail_min = float(cfg["trail_min_profit_r"])
    if profit_r is not None and profit_r + 1e-12 >= trail_min:
        cap = protective_sl_cap(
            is_buy=plan.is_buy,
            entry=plan.entry,
            stop=plan.stop,
            buffer=float(cfg["buffer"]),
            near_tp1=near,
            lock_profit_r=float(cfg["lock_profit_r"]),
            trail_min_profit_r=trail_min,
            profit_r=profit_r,
        )
        msg = _trail_position(
            plan,
            position,
            settings,
            digits,
            floor_override=cap,
            last_bar_field="last_pre_tp1_trail_bar_time",
        )
        if msg:
            messages.append(msg)
    return messages


def _apply_tp1_milestone_lock(
    plan: OpenTradePlan,
    position: Any,
    settings: Any,
    digits: int,
) -> str | None:
    """After TP1 partial: lock at least ``post_tp1_lock_profit_r`` (+ buffer), ratchet only."""
    lock_r = float(getattr(settings, "post_tp1_lock_profit_r", 0.5) or 0.5)
    if lock_r <= 0:
        return None
    buf = float(getattr(settings, "trail_breakeven_buffer_price", 0) or 0)
    from pa_agent.mt5_bridge.pre_tp1_protection import (
        should_tighten_sl,
        sl_price_for_locked_profit_r,
    )

    target = sl_price_for_locked_profit_r(
        is_buy=plan.is_buy,
        entry=plan.entry,
        stop=plan.stop,
        lock_r=lock_r,
        buffer=buf,
    )
    current_sl = float(position.sl or plan.stop)
    if not should_tighten_sl(
        is_buy=plan.is_buy,
        current_sl=current_sl,
        target_sl=target,
        digits=digits,
    ):
        return None
    if _modify_sl(position, target, digits):
        return f"plan {plan.plan_id}: TP1 lock +{lock_r:.1f}R SL={target}"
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


def _record_plan_outcome(plan: OpenTradePlan) -> None:
    """Write fill/exit/PnL from MT5 deal history before the plan file is deleted."""
    try:
        from pa_agent.mt5_bridge.deal_history import summarize_plan_from_mt5
        from pa_agent.mt5_bridge.execution_audit import log_plan_outcome

        summary = summarize_plan_from_mt5(plan)
        if summary is None:
            return
        log_plan_outcome(
            plan.plan_id,
            symbol=plan.symbol,
            lane_id=plan.lane_id,
            magic=int(plan.magic),
            outcome=summary,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("plan outcome logging failed for %s: %s", plan.plan_id, exc)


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
        mt5 = _mt5()
        term = mt5.terminal_info()
        if term is None or not getattr(term, "connected", False):
            logger.warning(
                "plan %s: skip remove — MT5 not connected (position query unreliable)",
                plan.plan_id,
            )
            try:
                from pa_agent.mt5_bridge.execution_store import log_operation

                log_operation(
                    category="plan",
                    action="delete_skipped_no_mt5",
                    plan_id=plan.plan_id,
                    detail={"reason": "mt5_not_connected"},
                )
            except Exception:
                pass
            return messages
        _record_plan_outcome(plan)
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

    if not plan.tp1_partial_done:
        messages.extend(
            _process_pre_tp1_protection(
                plan,
                pos,
                settings,
                digits,
                bid=float(tick.bid),
                ask=float(tick.ask),
            )
        )
        pos = _position_by_ticket(plan.ticket_a) or pos
        if pos is None:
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
                if pos is not None:
                    lock_msg = _apply_tp1_milestone_lock(plan, pos, settings, digits)
                    if lock_msg:
                        messages.append(lock_msg)
        elif close_vol >= float(pos.volume) - 1e-12:
            plan.tp1_partial_done = True
            update_plan(plan)
            lock_msg = _apply_tp1_milestone_lock(plan, pos, settings, digits)
            if lock_msg:
                messages.append(lock_msg)

    if plan.tp1_partial_done and pos is not None:
        plan.mfe_mark_price = update_mfe_mark(
            is_buy=plan.is_buy,
            previous=plan.mfe_mark_price,
            bid=float(tick.bid),
            ask=float(tick.ask),
        )
        update_plan(plan)
        msg = _apply_breakeven_on_position(plan, pos, settings, digits)
        if msg:
            messages.append(msg)
        pos = _position_by_ticket(plan.ticket_a)
        if pos is not None:
            mfe = float(
                plan.mfe_mark_price if plan.mfe_mark_price is not None else float(tick.ask)
            )
            msg = _trail_position_post_tp1(
                plan,
                pos,
                settings,
                digits,
                mfe=mfe,
                bid=float(tick.bid),
                ask=float(tick.ask),
            )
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


def _pick_canonical_plan(group: list[OpenTradePlan]) -> OpenTradePlan:
    return max(group, key=lambda p: (p.created_at or "", p.plan_id))


def _dedupe_duplicate_plans(*, dry_run: bool) -> list[str]:
    """One position ticket → one plan file (drop older duplicates)."""
    messages: list[str] = []
    plans = list_plans()
    by_ticket: dict[int, list[OpenTradePlan]] = {}
    orphans: list[OpenTradePlan] = []

    for plan in plans:
        ticket = plan.ticket_a
        if plan.plan_mode == "single_tp1_trail":
            pos = _position_by_ticket(ticket) if ticket else None
            if pos is None:
                pos = _find_leg(plan.symbol, plan.magic, LEG_COMMENT_SINGLE)
            if pos is not None:
                ticket = int(pos.ticket)
        if ticket is None:
            orphans.append(plan)
            continue
        by_ticket.setdefault(ticket, []).append(plan)

    for ticket, group in by_ticket.items():
        if len(group) <= 1:
            continue
        canonical = _pick_canonical_plan(group)
        for plan in group:
            if plan.plan_id == canonical.plan_id:
                continue
            msg = (
                f"plan {plan.plan_id}: removed stale duplicate "
                f"(ticket={ticket}, kept={canonical.plan_id})"
            )
            if dry_run:
                messages.append(f"DRY {msg}")
            else:
                delete_plan(plan.plan_id)
                messages.append(msg)

    by_sym_magic: dict[tuple[str, int], list[OpenTradePlan]] = {}
    for plan in orphans:
        by_sym_magic.setdefault((plan.symbol, plan.magic), []).append(plan)
    for group in by_sym_magic.values():
        if len(group) <= 1:
            continue
        canonical = _pick_canonical_plan(group)
        for plan in group:
            if plan.plan_id == canonical.plan_id:
                continue
            msg = (
                f"plan {plan.plan_id}: removed stale orphan "
                f"(kept={canonical.plan_id})"
            )
            if dry_run:
                messages.append(f"DRY {msg}")
            else:
                delete_plan(plan.plan_id)
                messages.append(msg)
    return messages


def process_open_plans(settings: Any, *, dry_run: bool = False) -> list[str]:
    """Breakeven + 15m trail (dual-leg B, or single-leg after TP1 partial)."""
    messages: list[str] = []
    mt5 = _mt5()
    sym_info = mt5.symbol_info(str(getattr(settings, "symbol", "XAUUSD")))
    digits = int(sym_info.digits) if sym_info else 2

    dup_msgs = _dedupe_duplicate_plans(dry_run=dry_run)
    if dup_msgs and not dry_run:
        for msg in dup_msgs:
            logger.info(msg)
    messages.extend(dup_msgs)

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
