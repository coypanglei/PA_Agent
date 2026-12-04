"""Send PA decisions to MT5 via MetaTrader5 Python API."""
from __future__ import annotations

import copy
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from pa_agent.mt5_bridge.execution_audit import decision_snapshot
from pa_agent.util.trade_metrics import compute_risk_reward, min_risk_reward_ratio

from pa_agent.mt5_bridge.decision import ExecutionPlan, plan_from_decision
from pa_agent.mt5_bridge.plans_store import (
    LEG_COMMENT_A,
    LEG_COMMENT_B,
    LEG_COMMENT_SINGLE,
    OpenTradePlan,
    prune_stale_plans,
    save_plan,
)
from pa_agent.mt5_bridge.session import Mt5Session
from pa_agent.mt5_bridge.sizing import lots_for_risk, split_volume_two_legs

logger = logging.getLogger(__name__)


@dataclass
class ExecutionResult:
    ok: bool
    dry_run: bool
    message: str
    retcode: int | None = None
    order_ticket: int | None = None
    volume: float | None = None
    audit: dict[str, Any] = field(default_factory=dict)


def _pending_orders_for(symbol: str, magic: int) -> list[Any]:
    import MetaTrader5 as mt5  # type: ignore[import]

    out: list[Any] = []
    for o in mt5.orders_get(symbol=symbol) or ():
        if int(o.magic) == magic:
            out.append(o)
    return out


def _cancel_pending_orders(symbol: str, magic: int) -> int:
    import MetaTrader5 as mt5  # type: ignore[import]

    n = 0
    for o in _pending_orders_for(symbol, magic):
        req = {"action": mt5.TRADE_ACTION_REMOVE, "order": int(o.ticket)}
        res = mt5.order_send(req)
        if res is not None and res.retcode == mt5.TRADE_RETCODE_DONE:
            n += 1
        else:
            logger.warning("cancel pending %s failed: %s", o.ticket, res)
    return n


def _count_positions(symbol: str, magic: int) -> int:
    import MetaTrader5 as mt5  # type: ignore[import]

    n = 0
    for p in mt5.positions_get(symbol=symbol) or ():
        if int(p.magic) == magic:
            n += 1
    return n


def _positions_for(symbol: str, magic: int) -> list[Any]:
    import MetaTrader5 as mt5  # type: ignore[import]

    out: list[Any] = []
    positions = mt5.positions_get(symbol=symbol)
    if not positions:
        return out
    for p in positions:
        if int(p.magic) == magic:
            out.append(p)
    return out


def _close_opposite(plan: ExecutionPlan, magic: int) -> None:
    import MetaTrader5 as mt5  # type: ignore[import]

    for p in _positions_for(plan.symbol, magic):
        if plan.is_buy and p.type != mt5.POSITION_TYPE_SELL:
            continue
        if not plan.is_buy and p.type != mt5.POSITION_TYPE_BUY:
            continue
        tick = mt5.symbol_info_tick(plan.symbol)
        if tick is None:
            continue
        close_type = mt5.ORDER_TYPE_SELL if p.type == mt5.POSITION_TYPE_BUY else mt5.ORDER_TYPE_BUY
        price = tick.bid if close_type == mt5.ORDER_TYPE_SELL else tick.ask
        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": plan.symbol,
            "volume": p.volume,
            "type": close_type,
            "position": p.ticket,
            "price": price,
            "deviation": 30,
            "magic": magic,
            "comment": "PA bridge close opposite",
        }
        res = mt5.order_send(req)
        logger.info("close opposite ticket=%s res=%s", p.ticket, res)


def _resolve_filling(sym_info: Any) -> Any:
    import MetaTrader5 as mt5  # type: ignore[import]

    filling = mt5.ORDER_FILLING_IOC
    if hasattr(sym_info, "filling_mode"):
        _FILL_FOK, _FILL_IOC = 1, 2
        fm = int(sym_info.filling_mode)
        if fm & _FILL_FOK:
            filling = mt5.ORDER_FILLING_FOK
        elif fm & _FILL_IOC:
            filling = mt5.ORDER_FILLING_IOC
    return filling


def _order_request(
    *,
    plan: ExecutionPlan,
    settings: Any,
    sym_info: Any,
    volume: float,
    sl: float,
    tp: float,
    magic: int,
    comment: str,
    price: float,
    action: int,
    order_type: int,
) -> dict[str, Any]:
    import MetaTrader5 as mt5  # type: ignore[import]

    req = {
        "action": action,
        "symbol": plan.symbol,
        "volume": volume,
        "type": order_type,
        "price": price,
        "sl": sl,
        "tp": tp,
        "deviation": int(getattr(settings, "max_slippage_points", 30)),
        "magic": magic,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": _resolve_filling(sym_info),
    }
    expiry = _pending_expiration(settings, sym_info, plan.symbol, action)
    if expiry is not None:
        req["type_time"] = mt5.ORDER_TIME_SPECIFIED
        req["expiration"] = expiry
    return req


_SYMBOL_EXPIRATION_SPECIFIED = 4  # SYMBOL_EXPIRATION_SPECIFIED flag in symbol_info.expiration_mode


def _pending_expiration(settings: Any, sym_info: Any, symbol: str, action: int) -> int | None:
    """Server-scale epoch when a resting order should expire (None = keep GTC)."""
    import MetaTrader5 as mt5  # type: ignore[import]

    bars = int(getattr(settings, "pending_expire_bars", 0) or 0)
    if bars <= 0 or action != mt5.TRADE_ACTION_PENDING:
        return None
    mode = int(getattr(sym_info, "expiration_mode", 0) or 0)
    if mode and not (mode & _SYMBOL_EXPIRATION_SPECIFIED):
        logger.warning("%s does not allow ORDER_TIME_SPECIFIED; pending stays GTC", symbol)
        return None
    tick = mt5.symbol_info_tick(symbol)
    server_now = int(getattr(tick, "time", 0) or 0)
    if server_now <= 0:
        return None
    return server_now + bars * 15 * 60


def _resolve_price_action(
    plan: ExecutionPlan,
    tick: Any,
    digits: int,
) -> tuple[int, int, float]:
    import MetaTrader5 as mt5  # type: ignore[import]

    if plan.order_type == "市价单":
        order_type = mt5.ORDER_TYPE_BUY if plan.is_buy else mt5.ORDER_TYPE_SELL
        price = tick.ask if plan.is_buy else tick.bid
        action = mt5.TRADE_ACTION_DEAL
    elif plan.order_type == "限价单":
        order_type = mt5.ORDER_TYPE_BUY_LIMIT if plan.is_buy else mt5.ORDER_TYPE_SELL_LIMIT
        price = round(plan.entry, digits)
        action = mt5.TRADE_ACTION_PENDING
    else:
        order_type = mt5.ORDER_TYPE_BUY_STOP if plan.is_buy else mt5.ORDER_TYPE_SELL_STOP
        price = round(plan.entry, digits)
        action = mt5.TRADE_ACTION_PENDING
    return action, order_type, price


def _find_ticket_by_comment(symbol: str, magic: int, comment: str) -> int | None:
    import MetaTrader5 as mt5  # type: ignore[import]

    for p in mt5.positions_get(symbol=symbol) or ():
        if int(p.magic) != magic:
            continue
        if str(p.comment or "").startswith(comment):
            return int(p.ticket)
    return None


def _send_leg(
    *,
    plan: ExecutionPlan,
    settings: Any,
    sym_info: Any,
    volume: float,
    sl: float,
    tp: float,
    magic: int,
    comment: str,
    price: float,
    action: int,
    order_type: int,
    dry_run: bool,
) -> tuple[bool, str, int | None]:
    import MetaTrader5 as mt5  # type: ignore[import]

    req = _order_request(
        plan=plan,
        settings=settings,
        sym_info=sym_info,
        volume=volume,
        sl=sl,
        tp=tp,
        magic=magic,
        comment=comment,
        price=price,
        action=action,
        order_type=order_type,
    )
    side = "BUY" if plan.is_buy else "SELL"
    msg = (
        f"{'DRY ' if dry_run else ''}{comment} {plan.order_type} {side} "
        f"{plan.symbol} vol={volume} px={price} sl={sl} tp={tp or 0}"
    )
    if dry_run:
        logger.info(msg)
        return True, msg, None
    res = mt5.order_send(req)
    if res is None:
        return False, f"{msg} order_send None: {mt5.last_error()}", None
    ok = res.retcode == mt5.TRADE_RETCODE_DONE
    ticket: int | None = None
    if ok and action == mt5.TRADE_ACTION_DEAL:
        time.sleep(0.15)
        ticket = _find_ticket_by_comment(plan.symbol, magic, comment)
    return ok, msg + f" retcode={res.retcode}", ticket


def _execute_single_leg(
    plan: ExecutionPlan,
    settings: Any,
    sym_info: Any,
    volume: float,
    magic: int,
    tick: Any,
    digits: int,
) -> ExecutionResult:
    sl = round(plan.stop, digits)
    tp = round(plan.take_profit, digits)
    action, order_type, price = _resolve_price_action(plan, tick, digits)
    ok, msg, ticket = _send_leg(
        plan=plan,
        settings=settings,
        sym_info=sym_info,
        volume=volume,
        sl=sl,
        tp=tp,
        magic=magic,
        comment="PA bridge",
        price=price,
        action=action,
        order_type=order_type,
        dry_run=bool(settings.dry_run),
    )
    return ExecutionResult(ok, bool(settings.dry_run), msg, volume=volume, order_ticket=ticket)


def _execute_tp1_trail(
    plan: ExecutionPlan,
    settings: Any,
    sym_info: Any,
    total_volume: float,
    magic: int,
    tick: Any,
    digits: int,
) -> ExecutionResult:
    ratio = float(getattr(settings, "leg_a_volume_ratio", 0.5))
    split = split_volume_two_legs(total_volume, ratio, sym_info)
    if split is None:
        msg = (
            f"tp1_trail needs two min lots (total={total_volume}); "
            "fallback to single leg at TP1"
        )
        logger.warning(msg)
        return _execute_single_leg(plan, settings, sym_info, total_volume, magic, tick, digits)

    vol_a, vol_b = split
    sl = round(plan.stop, digits)
    tp1 = round(plan.take_profit, digits)
    tp_b = 0.0
    if getattr(settings, "leg_b_use_tp2_cap", False) and plan.take_profit_2:
        tp_b = round(plan.take_profit_2, digits)

    action, order_type, price = _resolve_price_action(plan, tick, digits)
    dry = bool(settings.dry_run)
    ok_a, msg_a, ticket_a = _send_leg(
        plan=plan,
        settings=settings,
        sym_info=sym_info,
        volume=vol_a,
        sl=sl,
        tp=tp1,
        magic=magic,
        comment=LEG_COMMENT_A,
        price=price,
        action=action,
        order_type=order_type,
        dry_run=dry,
    )
    if not ok_a:
        return ExecutionResult(False, dry, msg_a, volume=total_volume)

    ok_b, msg_b, ticket_b = _send_leg(
        plan=plan,
        settings=settings,
        sym_info=sym_info,
        volume=vol_b,
        sl=sl,
        tp=tp_b,
        magic=magic,
        comment=LEG_COMMENT_B,
        price=price,
        action=action,
        order_type=order_type,
        dry_run=dry,
    )
    if not ok_b:
        return ExecutionResult(False, dry, f"{msg_a}; leg B failed: {msg_b}", volume=total_volume)

    plan_id = plan.decision_id or str(uuid.uuid4())
    trade_plan = OpenTradePlan(
        plan_id=plan_id,
        symbol=plan.symbol,
        is_buy=plan.is_buy,
        entry=plan.entry,
        stop=plan.stop,
        tp1=plan.take_profit,
        tp2=plan.take_profit_2,
        magic=magic,
        ticket_a=ticket_a,
        ticket_b=ticket_b,
        lane_id=plan.lane_id,
        lane_label=plan.lane_label,
    )
    if not dry:
        stale = prune_stale_plans(
            symbol=plan.symbol, magic=magic, keep_plan_id=plan_id
        )
        if stale:
            logger.info(
                "Removed stale plans for %s magic=%s: %s",
                plan.symbol,
                magic,
                stale,
            )
        save_plan(trade_plan)

    combined = (
        f"{'DRY ' if dry else ''}tp1_trail A→TP1 vol={vol_a} B→trail vol={vol_b} | "
        f"{msg_a} | {msg_b}"
    )
    return ExecutionResult(True, dry, combined, volume=total_volume, order_ticket=ticket_b)


def _execute_single_tp1_trail(
    plan: ExecutionPlan,
    settings: Any,
    sym_info: Any,
    total_volume: float,
    magic: int,
    tick: Any,
    digits: int,
) -> ExecutionResult:
    """One order: SL on broker, TP1 via partial close, remainder trailed in serve."""
    sl = round(plan.stop, digits)
    action, order_type, price = _resolve_price_action(plan, tick, digits)
    dry = bool(settings.dry_run)
    ok, msg, ticket = _send_leg(
        plan=plan,
        settings=settings,
        sym_info=sym_info,
        volume=total_volume,
        sl=sl,
        tp=0.0,
        magic=magic,
        comment=LEG_COMMENT_SINGLE,
        price=price,
        action=action,
        order_type=order_type,
        dry_run=dry,
    )
    if not ok:
        return ExecutionResult(False, dry, msg, volume=total_volume)

    plan_id = plan.decision_id or str(uuid.uuid4())
    trade_plan = OpenTradePlan(
        plan_id=plan_id,
        symbol=plan.symbol,
        is_buy=plan.is_buy,
        entry=plan.entry,
        stop=plan.stop,
        tp1=plan.take_profit,
        tp2=plan.take_profit_2,
        magic=magic,
        ticket_a=ticket,
        ticket_b=None,
        plan_mode="single_tp1_trail",
        initial_volume=total_volume,
        lane_id=plan.lane_id,
        lane_label=plan.lane_label,
    )
    if not dry:
        stale = prune_stale_plans(
            symbol=plan.symbol, magic=magic, keep_plan_id=plan_id
        )
        if stale:
            logger.info(
                "Removed stale plans for %s magic=%s: %s",
                plan.symbol,
                magic,
                stale,
            )
        save_plan(trade_plan)

    summary = (
        f"{'DRY ' if dry else ''}single_tp1_trail vol={total_volume} "
        f"SL={sl} TP1_partial={plan.take_profit} trail_remainder | {msg}"
    )
    return ExecutionResult(True, dry, summary, volume=total_volume, order_ticket=ticket)


def _risk_overshoot_message(
    settings: Any,
    *,
    sym_info: Any,
    entry: float,
    stop: float,
    volume: float,
    equity: float,
    risk_pct: float,
) -> str | None:
    """Message when min-lot rounding makes real risk exceed target x ``max_risk_overshoot_ratio``."""
    ratio = float(getattr(settings, "max_risk_overshoot_ratio", 0) or 0)
    if ratio <= 0 or equity <= 0 or risk_pct <= 0:
        return None
    from pa_agent.mt5_bridge.risk_guard import money_per_price_unit_per_lot

    per_unit = money_per_price_unit_per_lot(sym_info)
    if per_unit is None:
        return None
    actual_pct = abs(float(entry) - float(stop)) * float(volume) * per_unit / equity * 100.0
    if actual_pct > risk_pct * ratio + 1e-9:
        return (
            f"risk_guard: min lot {volume} risks {actual_pct:.2f}% of equity vs target "
            f"{risk_pct:g}% (x{ratio:g} cap) - stop too wide for account size, skipped"
        )
    return None


def _account_risk_check(
    settings: Any,
    *,
    plan: ExecutionPlan,
    sym_info: Any,
    magic: int,
    equity: float,
    volume: float,
) -> Any | None:
    """Cross-lane guard (total open risk / daily loss). None when it cannot run."""
    try:
        from pa_agent.mt5_bridge.risk_guard import check_account_risk

        magics = [magic]
        try:
            from pa_agent.config.paths import SETTINGS_JSON_PATH
            from pa_agent.config.settings import load_settings
            from pa_agent.mt5_bridge.magic_registry import all_pa_magic_numbers

            magics = sorted({*all_pa_magic_numbers(load_settings(SETTINGS_JSON_PATH)), magic})
        except Exception:  # noqa: BLE001
            pass
        return check_account_risk(
            settings=settings,
            magics=magics,
            this_magic=magic,
            symbol=plan.symbol,
            symbol_info=sym_info,
            equity=equity,
            new_volume=volume,
            entry=plan.entry,
            stop=plan.stop,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("account risk check skipped: %s", exc)
        return None


def execute_plan(
    plan: ExecutionPlan,
    *,
    settings: Any,
    session: Mt5Session | None = None,
) -> ExecutionResult:
    """Execute one plan using ``settings`` (Mt5ExecutionSettings-like)."""
    own_session = session is None
    sess = session or Mt5Session(terminal_path=getattr(settings, "terminal_path", ""))
    if own_session:
        sess.connect()
    try:
        import MetaTrader5 as mt5  # type: ignore[import]

        sym_info = sess.ensure_symbol(plan.symbol)
        acc = mt5.account_info()
        if acc is None:
            return ExecutionResult(False, bool(settings.dry_run), "account_info unavailable")

        ml = float(acc.margin_level or 0)
        min_ml = float(getattr(settings, "min_margin_level", 0) or 0)
        if min_ml > 0 and ml > 0 and ml < min_ml:
            return ExecutionResult(
                False,
                bool(settings.dry_run),
                f"margin_level {ml:.1f} below min {min_ml:.1f}",
            )

        magic = int(getattr(settings, "magic_number", 20260410))
        if getattr(settings, "allow_new_entry_only_when_flat", True):
            open_n = _count_positions(plan.symbol, magic)
            if open_n > 0:
                return ExecutionResult(
                    False,
                    bool(settings.dry_run),
                    f"skip: {open_n} PA position(s) already open on {plan.symbol}",
                )
        if getattr(settings, "cancel_pending_before_new_entry", True) and not settings.dry_run:
            removed = _cancel_pending_orders(plan.symbol, magic)
            if removed:
                logger.info("cancelled %s pending order(s) on %s before new entry", removed, plan.symbol)

        max_pos = int(getattr(settings, "max_positions_per_symbol", 2))
        if _count_positions(plan.symbol, magic) >= max_pos:
            if getattr(settings, "close_opposite_before_entry", True):
                _close_opposite(plan, magic)
            if _count_positions(plan.symbol, magic) >= max_pos:
                return ExecutionResult(
                    False,
                    bool(settings.dry_run),
                    f"max positions ({max_pos}) already open on {plan.symbol}",
                )

        equity = float(acc.equity or acc.balance or 0)
        risk_pct = float(getattr(settings, "risk_percent_per_trade", 1.0))
        use_fixed = float(getattr(settings, "fixed_lots", 0) or 0)
        if use_fixed > 0:
            volume = use_fixed
        else:
            sized = lots_for_risk(
                symbol_info=sym_info,
                entry=plan.entry,
                stop=plan.stop,
                equity=equity,
                risk_percent=risk_pct,
            )
            if sized is None or sized <= 0:
                return ExecutionResult(False, bool(settings.dry_run), "lot size calculation failed")
            volume = sized
            over = _risk_overshoot_message(
                settings,
                sym_info=sym_info,
                entry=plan.entry,
                stop=plan.stop,
                volume=volume,
                equity=equity,
                risk_pct=risk_pct,
            )
            if over:
                logger.warning("%s", over)
                return ExecutionResult(
                    False,
                    bool(settings.dry_run),
                    over,
                    audit={"risk_guard": {"reason_code": "risk_min_lot_overshoot", "message": over}},
                )

        guard = _account_risk_check(
            settings,
            plan=plan,
            sym_info=sym_info,
            magic=magic,
            equity=equity,
            volume=volume,
        )
        if guard is not None and not guard.allowed:
            logger.warning("%s", guard.message)
            return ExecutionResult(
                False,
                bool(settings.dry_run),
                guard.message,
                audit={
                    "risk_guard": {
                        "reason_code": guard.reason_code,
                        "message": guard.message,
                        **guard.details,
                    }
                },
            )

        tick = mt5.symbol_info_tick(plan.symbol)
        if tick is None:
            return ExecutionResult(False, bool(settings.dry_run), "no tick")

        digits = int(sym_info.digits)
        mode = str(getattr(settings, "entry_legs_mode", "single") or "single")
        if mode == "single_tp1_trail":
            return _execute_single_tp1_trail(
                plan, settings, sym_info, volume, magic, tick, digits
            )
        if mode == "tp1_trail":
            return _execute_tp1_trail(
                plan, settings, sym_info, volume, magic, tick, digits
            )
        return _execute_single_leg(plan, settings, sym_info, volume, magic, tick, digits)
    finally:
        if own_session:
            sess.disconnect()


def pa_has_active_bridge_work(settings: Any, session: Mt5Session | None = None) -> bool:
    """Open PA plan file and/or unfilled pending orders on configured symbol/magic."""
    from pa_agent.mt5_bridge.plans_store import list_plans

    if list_plans():
        return True
    own_session = session is None
    sess = session or Mt5Session(terminal_path=getattr(settings, "terminal_path", ""))
    if own_session:
        sess.connect()
    try:
        symbol = str(getattr(settings, "symbol", "XAUUSD") or "XAUUSD")
        magics: list[int] = [int(getattr(settings, "magic_number", 20260410))]
        try:
            from pa_agent.config.paths import SETTINGS_JSON_PATH
            from pa_agent.config.settings import load_settings
            from pa_agent.mt5_bridge.magic_registry import all_pa_magic_numbers

            magics = all_pa_magic_numbers(load_settings(SETTINGS_JSON_PATH))
        except Exception:  # noqa: BLE001
            pass
        for magic in magics:
            if _pending_orders_for(symbol, magic):
                return True
        return False
    finally:
        if own_session:
            sess.disconnect()


def cancel_pa_pending_orders(settings: Any, session: Mt5Session | None = None) -> int:
    """Cancel all pending orders for configured symbol/magic (does not close positions)."""
    own_session = session is None
    sess = session or Mt5Session(terminal_path=getattr(settings, "terminal_path", ""))
    if own_session:
        sess.connect()
    try:
        symbol = str(getattr(settings, "symbol", "XAUUSD") or "XAUUSD")
        magic = int(getattr(settings, "magic_number", 20260410))
        if getattr(settings, "dry_run", True):
            n = len(_pending_orders_for(symbol, magic))
            logger.info("DRY cancel %s pending on %s", n, symbol)
            return n
        return _cancel_pending_orders(symbol, magic)
    finally:
        if own_session:
            sess.disconnect()


def execute_decision(
    decision: dict[str, Any],
    *,
    settings: Any,
    risk_settings: Any = None,
    session: Mt5Session | None = None,
) -> ExecutionResult:
    symbol = str(getattr(settings, "symbol", "XAUUSD") or "XAUUSD")
    original = copy.deepcopy(decision)
    dec = dict(decision)
    min_rr = min_risk_reward_ratio(risk_settings=risk_settings)
    audit: dict[str, Any] = {
        "decision_intent": decision_snapshot(original),
        "min_rr": min_rr,
        "gate": {},
    }

    own_session = session is None
    sess = session or Mt5Session(terminal_path=getattr(settings, "terminal_path", ""))
    if own_session:
        sess.connect()
    try:
        return _execute_decision_connected(
            dec,
            symbol=symbol,
            settings=settings,
            risk_settings=risk_settings,
            session=sess,
            audit=audit,
        )
    finally:
        if own_session:
            sess.disconnect()


def _execute_decision_connected(
    dec: dict[str, Any],
    *,
    symbol: str,
    settings: Any,
    risk_settings: Any,
    session: Mt5Session,
    audit: dict[str, Any],
) -> ExecutionResult:
    try:
        session.ensure_symbol(symbol)
    except Exception as exc:  # noqa: BLE001
        return ExecutionResult(
            False,
            bool(settings.dry_run),
            f"gate: MT5 symbol not ready ({exc})",
            audit=audit,
        )

    if getattr(settings, "execution_gate_enabled", True):
        from pa_agent.mt5_bridge.execution_gate import apply_execution_gate

        gate = apply_execution_gate(
            dec,
            mt5_settings=settings,
            risk_settings=risk_settings,
            symbol=symbol,
            session=session,
        )
        audit["gate"] = {
            "allowed": gate.allowed,
            "message": gate.message,
            "reason_code": gate.reason_code,
            "context": gate.context,
        }
        if not gate.allowed:
            return ExecutionResult(
                False,
                bool(settings.dry_run),
                gate.message,
                audit=audit,
            )
        dec = gate.decision
    else:
        audit["gate"] = {
            "allowed": True,
            "message": "gate: disabled",
            "reason_code": "gate_disabled",
            "context": None,
        }

    try:
        entry = float(dec.get("entry_price"))
        sl = float(dec.get("stop_loss_price"))
        tp = float(dec.get("take_profit_price"))
        rr = compute_risk_reward(entry, tp, sl, dec.get("order_direction"))
        if rr is not None:
            audit["rr_at_exec"] = {
                "ratio": float(rr["ratio"]),
                "ratio_text": rr.get("ratio_text"),
                "risk": float(rr["risk"]),
                "reward": float(rr["reward"]),
            }
    except (TypeError, ValueError):
        pass
    audit["decision_at_exec"] = decision_snapshot(dec)

    plan = plan_from_decision(dec, default_symbol=symbol)
    if plan is None:
        return ExecutionResult(
            True,
            bool(settings.dry_run),
            "no tradable decision (skip)",
            audit=audit,
        )
    result = execute_plan(plan, settings=settings, session=session)
    extra = result.audit or {}
    result.audit = audit
    if extra:
        audit.update(extra)
    return result
