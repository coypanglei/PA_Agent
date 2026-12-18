"""MT5 implementation of the Broker protocol.

Every signal is ONE broker order with SL = stop and TP = remote target, so a
crashed engine still leaves a fully protected trade. While running, the engine
watches the tick: once price reaches TP1 it closes ``partial_lots`` of that
same position at market, then moves the stop of the rest to breakeven and
trails it - the same lifecycle SimBroker models with fractional legs.

Orders are tagged ``comment = "pe:<signal_id>"`` and magic in
[magic_base, magic_base + 100).
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import time
from dataclasses import asdict
from typing import TYPE_CHECKING, Any, Callable

from pa_engine.config import Params
from pa_engine.core.types import Leg, Position, Signal, Trade
from pa_engine.data.server_time import utc_ms_to_server_ms
from pa_engine.data.store import SymbolSpec
from pa_engine.engine.state_store import EngineState, LiveTrade
from pa_engine.exec.rules import ratchet_sl, ratchet_sl_scaled
from pa_engine.exec.send_result import classify_trade_result, is_definitive_rejection
from pa_engine.risk.sizing import risk_multiplier, size_lots

if TYPE_CHECKING:
    from pa_engine.engine.core import Engine

logger = logging.getLogger(__name__)

SETUP_CODE = {"trend_pullback": 1, "range_fade": 2, "failed_breakout": 3, "breakout_retest": 4}


MAX_COMMENT = 31  # MT5 truncates order comments beyond this


def _comment(sig_id: str, tag: str = "") -> str:
    """``pe:<tag>:<signal_id>`` when a tag is set, else ``pe:<signal_id>``.

    The tag lets two engines on one account be told apart in the MT5 terminal,
    and keeps ``_parse_comment`` usable for both formats.
    """
    prefix = f"pe:{tag}:" if tag else "pe:"
    keep = MAX_COMMENT - len(prefix)
    return prefix + sig_id[: max(keep, 1)]


def _parse_comment(comment: str) -> str | None:
    """Return the signal id from ``pe:<id>`` or ``pe:<tag>:<id>`` (None for pe:close:*).

    Ambiguity: with a tag the id may have been truncated, so callers that need an
    exact match fall back to the stored ticket. Returns the *last* segment.
    """
    parts = (comment or "").split(":")
    if len(parts) >= 2 and parts[0] == "pe" and parts[1] != "close":
        return parts[-1]
    return None


def _server_offset_ms() -> int:
    now = int(time.time() * 1000)
    return utc_ms_to_server_ms(now) - now


class Mt5Broker:
    def __init__(
        self,
        params: Params,
        spec: SymbolSpec,
        state: EngineState,
        *,
        magic_base: int = 20270000,
        tag: str = "",
        dry: bool = False,
        deviation: int = 30,
        on_event: Callable[[dict], None] | None = None,
        tf_ms: int = 900_000,
    ):
        import MetaTrader5 as mt5

        self.mt5 = mt5
        self.p = params
        self.spec = spec
        self.state = state
        self.magic_base = magic_base
        self.tag = tag
        self.dry = dry
        self.deviation = deviation
        self.on_event = on_event or (lambda e: None)
        self.tf_ms = tf_ms
        self.symbol = params.symbol
        self._orders: list[Any] = []
        self._positions: list[Any] = []
        self._reported: set[int] = set()

    # ---- broker snapshots -------------------------------------------------
    def set_features(self, bars, features) -> None:
        """Publish the latest fully closed bar features for intrabar exits."""
        self._closed_features = (bars, features)

    def _ratchet(self, pos: Position) -> float | None:
        if self.p.exits.trail_gap_atr_scale > 0 and pos.tp1_done:
            context = getattr(self, "_closed_features", None)
            if context is None:
                return None
            bars, features = context
            return ratchet_sl_scaled(pos, self.p.exits, features, len(bars) - 1)
        return ratchet_sl(pos, self.p.exits)

    def _ours(self, magic: int) -> bool:
        return self.magic_base <= int(magic) < self.magic_base + 100

    def _bind_account(self) -> None:
        info = self.mt5.account_info()
        if info is None:
            raise RuntimeError("account_info unavailable")
        login, server = getattr(info, "login", None), getattr(info, "server", None)
        if login is None or server is None:
            raise RuntimeError("account identity unavailable")
        key = f"{server}:{login}"
        if self.state.account_key is None:
            self.state.account_key = key
            self.state.save()
        elif self.state.account_key != key:
            raise RuntimeError("MT5 account differs from persisted engine state")

    def refresh(self) -> None:
        mt5 = self.mt5
        orders = mt5.orders_get(symbol=self.symbol)
        if orders is None:
            raise RuntimeError(f"orders_get failed: {mt5.last_error()}")
        positions = mt5.positions_get(symbol=self.symbol)
        if positions is None:
            raise RuntimeError(f"positions_get failed: {mt5.last_error()}")
        # Publish only a complete successful snapshot.
        new_orders = [o for o in orders if self._ours(o.magic)]
        new_positions = [p for p in positions if self._ours(p.magic)]
        self._orders, self._positions = new_orders, new_positions

    def _prefix(self) -> str:
        return f"pe:{self.tag}:" if self.tag else "pe:"

    def _own_comment(self, comment: str) -> bool:
        """True when the broker comment was written by this instance."""
        return (comment or "").startswith(self._prefix())

    def _order_of(self, sig_id: str) -> Any | None:
        # Ticket first (authoritative), comment second; comments truncate at 31 chars.
        lt = self.state.trades.get(sig_id)
        want = _comment(sig_id, self.tag)
        for o in self._orders:
            if lt is not None and lt.order and int(o.ticket) == int(lt.order):
                return o
            if (o.comment or "") == want:
                return o
        return None

    def _position_of(self, sig_id: str) -> Any | None:
        lt = self.state.trades.get(sig_id)
        want = _comment(sig_id, self.tag)
        for p in self._positions:
            if lt is not None and lt.position and int(p.ticket) == int(lt.position):
                return p
            if (p.comment or "") == want or self._own_comment(p.comment) and _parse_comment(p.comment) == sig_id:
                return p
        return None

    def _filling(self) -> int:
        mt5 = self.mt5
        info = mt5.symbol_info(self.symbol)
        fm = int(getattr(info, "filling_mode", 0) or 0)
        if fm & 1:
            return mt5.ORDER_FILLING_FOK
        if fm & 2:
            return mt5.ORDER_FILLING_IOC
        return mt5.ORDER_FILLING_RETURN

    def _emit(self, event: dict) -> None:
        """Observability failures cannot change an already executed broker action."""
        try:
            self.on_event(event)
        except Exception:
            logger.exception("broker event delivery failed")

    def _send(self, req: dict, what: str) -> Any:
        if self.dry:
            self._emit({"kind": "dry_send", "what": what, "req": {k: v for k, v in req.items() if k != "type_filling"}})
            return None
        self._last_send_response = None
        res = self.mt5.order_send(req)
        self._last_send_response = res
        outcome = classify_trade_result(getattr(res, "retcode", None), filling_mode=req.get("type_filling"))
        ok = outcome in ("accepted", "completed", "partial_terminal", "partial_pending")
        self._emit({"kind": "order_send", "what": what, "ok": ok,
                       "retcode": getattr(res, "retcode", None), "comment": getattr(res, "comment", None),
                       "order": getattr(res, "order", None), "req_comment": req.get("comment")})
        if not ok:
            logger.warning("%s failed: %s %s", what, getattr(res, "retcode", None), self.mt5.last_error())
            return None
        return res

    def _market_close(self, p: Any, volume: float, what: str, tag: str) -> bool:
        mt5 = self.mt5
        tick = mt5.symbol_info_tick(self.symbol)
        self._last_send_response = None
        self._close_not_sent = tick is None
        if tick is None:
            return False
        is_buy = p.type == mt5.POSITION_TYPE_BUY
        self._last_close_filling = self._filling()
        return self._send({
            "action": mt5.TRADE_ACTION_DEAL, "symbol": self.symbol, "volume": float(volume),
            "type": mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY, "position": int(p.ticket),
            "price": float(tick.bid if is_buy else tick.ask), "deviation": self.deviation,
            "magic": int(p.magic), "comment": f"pe:close:{tag[:8]}", "type_filling": self._last_close_filling,
        }, what) is not None

    # ---- Broker protocol ----------------------------------------------------
    def pending(self) -> list[Signal]:
        """Unfilled signals still live at the broker OR just sent this bar.

        Reading state (not only the ``_orders`` snapshot) keeps the concurrency
        guard honest within the bar that placed the order.
        """
        out = []
        for sig_id, lt in self.state.trades.items():
            if lt.fill_price is not None:
                continue
            out.append(lt.sig)
        return out

    def positions(self) -> list[Position]:
        out = []
        for sig_id, lt in self.state.trades.items():
            if lt.fill_price is None:
                continue
            p = self._position_of(sig_id)
            if p is None:
                continue
            sig = lt.sig
            frac = lt.partial_lots / lt.lots if lt.lots > 0 and lt.partial_lots > 0 else 0.0
            legs = [Leg(frac=1.0 - frac, tp=sig.tp_remote)]
            if frac:
                legs.insert(0, Leg(frac=frac, tp=sig.tp1, closed=lt.tp1_done))
            init_sl = float(lt.init_sl or sig.stop)
            best = lt.best if lt.best is not None else lt.fill_price
            out.append(Position(
                id=sig_id, signal=sig, side=sig.side, fill_price=float(lt.fill_price), fill_idx=-1,
                fill_ts=int(lt.fill_ts or 0), sl=float(p.sl) if p.sl else init_sl, init_sl=init_sl, legs=legs,
                tp1_done=lt.tp1_done, best=float(best), worst=float(best), protected=lt.protected,
            ))
        return out

    def quote(self, sig: Signal) -> tuple[float, str | None]:
        """(risk in R units, reject reason) at the current equity; stores the lots on ``sig.meta`` for ``place``."""
        acct = self.mt5.account_info()
        equity = float(acct.equity) if acct is not None else 0.0
        if equity <= 0:
            return 0.0, "no_account"
        rp = self.p.risk
        mult = risk_multiplier(self.p, sig)
        lots, partial, why = size_lots(self.spec, equity=equity, risk_pct=rp.risk_pct * mult,
                                       stop_distance=sig.risk,
                                       tp1_frac=self.p.exits.tp1_frac, max_overshoot=rp.max_risk_overshoot_ratio)
        if why:
            return 0.0, why
        sig.meta["lots"], sig.meta["partial_lots"] = lots, partial
        return lots * sig.risk * self.spec.money_per_price_per_lot / equity * 100.0 / rp.risk_pct, None

    def place(self, sig: Signal) -> bool:
        if sig.id in self.state.trades or sig.id in self.state.completed_ids:
            return False
        if any(lt.send_state == "unknown" for lt in self.state.trades.values()):
            return False
        mt5 = self.mt5
        prices = (sig.entry, sig.stop, sig.tp1, sig.tp_remote)
        if (not all(math.isfinite(float(px)) and float(px) > 0 for px in prices)
                or sig.side not in (-1, 1) or sig.entry_type not in ("stop", "limit", "market")
                or sig.side * (sig.entry - sig.stop) <= 0
                or sig.side * (sig.tp1 - sig.entry) <= 0
                or sig.side * (sig.tp_remote - sig.entry) <= 0):
            return False
        acct = mt5.account_info()
        tick = mt5.symbol_info_tick(self.symbol)
        if acct is None or tick is None:
            self._emit({"kind": "place_skip", "id": sig.id, "why": "no account/tick"})
            return False
        if self.state.account_key is not None:
            key = f"{getattr(acct, 'server', None)}:{getattr(acct, 'login', None)}"
            if key != self.state.account_key:
                raise RuntimeError("MT5 account differs from persisted engine state")
        bid, ask = float(tick.bid), float(tick.ask)
        if not (math.isfinite(bid) and math.isfinite(ask) and 0 < bid <= ask):
            return False
        sg = getattr(self.p, "spread_gate", None)
        if sg is not None and getattr(sg, "enabled", False):
            live_spread = float(tick.ask) - float(tick.bid)
            max_sp = float(getattr(sg, "max_spread", 0.0) or 0.0)
            max_sp_atr = float(getattr(sg, "max_spread_atr", 0.0) or 0.0)
            atr = 0.0
            try:
                atr = float(((sig.meta or {}).get("features") or {}).get("atr") or 0.0)
            except Exception:
                atr = 0.0
            too_wide = (max_sp > 0 and live_spread > max_sp) or (
                max_sp_atr > 0 and atr > 0 and live_spread > max_sp_atr * atr
            )
            if too_wide:
                self._emit({"kind": "place_skip", "id": sig.id, "why": "spread_too_wide",
                               "spread": round(live_spread, 5), "max_spread": max_sp,
                               "max_spread_atr": max_sp_atr, "atr": round(atr, 4)})
                return False
        if sig.meta.get("lots"):
            lots, partial, why = float(sig.meta["lots"]), float(sig.meta.get("partial_lots") or 0.0), None
        else:
            mult = risk_multiplier(self.p, sig)
            lots, partial, why = size_lots(self.spec, equity=float(acct.equity),
                                           risk_pct=self.p.risk.risk_pct * mult,
                                           stop_distance=sig.risk, tp1_frac=self.p.exits.tp1_frac,
                                           max_overshoot=self.p.risk.max_risk_overshoot_ratio)
        if why:
            self._emit({"kind": "place_skip", "id": sig.id, "why": why})
            return False
        if (not all(math.isfinite(x) for x in (lots, partial))
                or lots < self.spec.volume_min or lots > self.spec.volume_max
                or partial < 0 or partial > lots):
            return False
        through = (sig.side == 1 and tick.ask >= sig.entry) or (sig.side == -1 and tick.bid <= sig.entry)
        market = sig.entry_type == "market" or (sig.entry_type == "stop" and through)
        if sig.entry_type == "limit" and ((sig.side == 1 and tick.ask <= sig.entry) or (sig.side == -1 and tick.bid >= sig.entry)):
            market = True
        if market:
            execution_price = float(tick.ask if sig.side == 1 else tick.bid)
            distance = sig.side * (execution_price - sig.stop)
            if (distance <= 0 or sig.side * (sig.tp1 - execution_price) <= 0
                    or sig.side * (sig.tp_remote - execution_price) <= 0):
                return False
            # A converted stop must not exceed its previously approved cash risk.
            if distance > sig.risk:
                step = self.spec.volume_step
                lots = math.floor((lots * sig.risk / distance) / step + 1e-9) * step
                if lots < self.spec.volume_min - 1e-9:
                    return False
                partial = min(partial, max(0.0, lots - self.spec.volume_min))
                partial = math.floor(partial / step + 1e-9) * step
                if partial < self.spec.volume_min - 1e-9:
                    partial = 0.0
            sig.meta["lots"], sig.meta["partial_lots"] = round(lots, 8), round(partial, 8)
        req = {
            "symbol": self.symbol, "volume": float(lots), "sl": float(sig.stop), "tp": float(sig.tp_remote),
            "deviation": self.deviation, "magic": self.magic_base + SETUP_CODE.get(sig.setup, 99),
            "comment": _comment(sig.id, self.tag), "type_filling": self._filling(),
        }
        if market:
            req.update(action=mt5.TRADE_ACTION_DEAL, type=mt5.ORDER_TYPE_BUY if sig.side == 1 else mt5.ORDER_TYPE_SELL,
                       price=float(tick.ask if sig.side == 1 else tick.bid), type_time=mt5.ORDER_TIME_GTC)
        else:
            if sig.entry_type == "stop":
                otype = mt5.ORDER_TYPE_BUY_STOP if sig.side == 1 else mt5.ORDER_TYPE_SELL_STOP
            else:
                otype = mt5.ORDER_TYPE_BUY_LIMIT if sig.side == 1 else mt5.ORDER_TYPE_SELL_LIMIT
            req.update(action=mt5.TRADE_ACTION_PENDING, type=otype, price=float(sig.entry),
                       type_time=mt5.ORDER_TIME_SPECIFIED,
                       expiration=int(utc_ms_to_server_ms(sig.expires_ts) // 1000))
        # Commit the intent before crossing the external side-effect boundary.
        lt = LiveTrade(signal=asdict(sig), lots=float(lots), partial_lots=float(partial),
                       init_sl=sig.stop, send_state="unknown")
        self.state.trades[sig.id] = lt
        try:
            self.state.save()
        except Exception:
            del self.state.trades[sig.id]
            raise
        res = self._send(req, f"place {'market' if market else 'pending'}")
        if res is None and not self.dry:
            response = getattr(self, "_last_send_response", None)
            # Timeout/connection failures remain unknown. Explicit server rejection
            # confirms no execution and can safely release the reserved intent.
            if is_definitive_rejection(getattr(response, "retcode", None)):
                del self.state.trades[sig.id]
                self.state.save()
            return False
        lt.order = int(getattr(res, "order", 0) or 0)
        lt.send_state = "accepted"
        self.state.save()
        # Refresh the broker snapshot immediately: ``pending()`` reads ``self._orders``,
        # so without this the just-placed order is invisible for the rest of the bar.
        # That let a second same-setup/same-side signal be placed in the same bar
        # (no `replaced` cancel) and kept `max_concurrent` from counting it.
        try:
            self.refresh()
        except Exception:  # noqa: BLE001 - snapshot refresh must not fail a placement
            logger.warning("refresh after place failed", exc_info=True)
        return True

    def cancel(self, sig_id: str, reason: str) -> None:
        """Release pending risk only after a completed cancellation.

        A missing snapshot or an accepted request does not confirm removal.
        Keep the record for reconciliation when the outcome is uncertain.
        """
        lt = self.state.trades.get(sig_id)
        if lt is None or lt.fill_price is not None:
            return
        o = self._order_of(sig_id)
        if not self.dry:
            if o is None:
                return
            res = self._send(
                {"action": self.mt5.TRADE_ACTION_REMOVE, "order": int(o.ticket)}, f"cancel {reason}")
            if res is None or res.retcode != self.mt5.TRADE_RETCODE_DONE:
                return
        del self.state.trades[sig_id]
        self.state.completed_ids.append(sig_id)
        self.state.save()

    def modify_sl(self, pos_id: str, sl: float) -> bool:
        tick = self.spec.tick_size
        sl = round(round(sl / tick) * tick, 8)
        requested_sl = sl
        p = self._position_of(pos_id)
        if p is None:
            return False
        side = 1 if p.type == self.mt5.POSITION_TYPE_BUY else -1
        info, t = self.mt5.symbol_info(self.symbol), self.mt5.symbol_info_tick(self.symbol)
        if info is not None and t is not None:
            px = float(t.bid if side == 1 else t.ask)
            gap = (int(info.trade_stops_level) + 1) * float(info.point)
            if side * (px - sl) < gap:
                sl = round(round((px - side * gap) / tick) * tick, 8)
        if p.sl and side * (sl - float(p.sl)) <= 0:
            return side * (float(p.sl) - requested_sl) >= -tick * 0.1
        res = self._send({"action": self.mt5.TRADE_ACTION_SLTP, "position": int(p.ticket), "symbol": self.symbol,
                          "sl": float(sl), "tp": float(p.tp)}, "modify_sl")
        return (res is not None and res.retcode == self.mt5.TRADE_RETCODE_DONE
                and side * (sl - requested_sl) >= -tick * 0.1)

    def close_position(self, pos_id: str, reason: str) -> None:
        lt = self.state.trades.get(pos_id)
        p = self._position_of(pos_id)
        if lt is None or p is None:
            return
        if lt.close_requested and lt.close_order:
            rows = self.mt5.history_orders_get(ticket=lt.close_order)
            terminal = {getattr(self.mt5, "ORDER_STATE_FILLED", 4), self.mt5.ORDER_STATE_CANCELED,
                        self.mt5.ORDER_STATE_EXPIRED, self.mt5.ORDER_STATE_REJECTED}
            if rows and all(o.state in terminal for o in rows):
                lt.close_requested = False
        if lt.close_requested:
            self._emit({"kind": "close_unresolved", "id": pos_id, "order": lt.close_order})
            return
        lt.close_order = 0
        lt.close_reason = reason
        lt.close_requested = True
        try:
            self.state.save()
        except Exception:
            lt.close_requested = False
            raise
        self._last_send_response = None
        self._close_not_sent = False
        self._market_close(p, float(p.volume), f"close {reason}", reason)
        response = self._last_send_response
        lt.close_order = int(getattr(response, "order", 0) or 0)
        outcome = classify_trade_result(getattr(response, "retcode", None),
                                        filling_mode=getattr(self, "_last_close_filling", None))
        if self._close_not_sent or outcome in ("completed", "partial_terminal", "rejected"):
            lt.close_requested = False
        self.state.save()

    # ---- lifecycle sync (fill, TP1 partial -> breakeven, close) -------------
    def sync(self, engine: "Engine") -> None:
        self._bind_account()
        self.refresh()
        changed = False
        unresolved = []
        tick = self.mt5.symbol_info_tick(self.symbol)
        for sig_id, lt in list(self.state.trades.items()):
            if lt.send_state == "unknown" and not lt.order:
                self._recover_unknown(sig_id, lt)
            p = self._position_of(sig_id)
            order = self._order_of(sig_id)
            if order is not None and (lt.order != int(order.ticket) or lt.send_state == "unknown"):
                lt.order = int(order.ticket)
                lt.send_state = "accepted"
                changed = True
            sig = lt.sig
            if lt.fill_price is None:
                if p is not None:
                    lt.position = int(p.ticket)
                    lt.send_state = "accepted"
                    lt.fill_price = float(p.price_open)
                    lt.fill_ts = (int(p.time_msc) - _server_offset_ms()) // self.tf_ms * self.tf_ms
                    lt.init_sl = float(lt.init_sl or sig.stop)
                    self.state.save()
                    changed = True
                    self._emit({"kind": "filled", "id": sig_id, "price": lt.fill_price, "setup": sig.setup,
                                   "side": sig.side, "sl": lt.init_sl, "tp1": sig.tp1, "tp_remote": sig.tp_remote,
                                   "lots": float(p.volume), "partial_lots": lt.partial_lots})
                elif self._order_of(sig_id) is None and not self.dry:
                    if self._filled_and_gone(lt):
                        changed = True
                    elif self._pending_terminal(lt):
                        del self.state.trades[sig_id]
                        self.state.completed_ids.append(sig_id)
                        changed = True
                        self._emit({"kind": "pending_gone", "id": sig_id})
                        continue
                    else:
                        unresolved.append(f"pending history unresolved: {sig_id}")
                        continue
            if lt.fill_price is None:
                continue
            if p is None:
                trade = self._closed_trade(sig_id, lt)
                if trade is None:
                    unresolved.append(f"position history unresolved: {sig_id}")
                    continue
                del self.state.trades[sig_id]
                self.state.completed_ids.append(sig_id)
                changed = True
                if trade is not None:
                    engine.on_trade_closed(trade)
                    self.state.book = {"day": engine.book.day, "realized_r": engine.book.realized_r,
                                       "consecutive_losses": engine.book.consecutive_losses}
                    self.state.save()
                    self._emit({"kind": "closed", "id": sig_id, "r": round(trade.r, 3), "reason": trade.exit_reason,
                                   "trade": asdict(trade)})
                elif not self.dry:
                    self._emit({"kind": "closed_untracked", "id": sig_id})
                continue
            if lt.tp1_sl_pending:
                self._protect_tp1(engine, sig_id, lt)
            if lt.close_reason is not None:
                # Continue a durable exit across restarts; never overlap TP1 reductions.
                self.close_position(sig_id, lt.close_reason)
                continue
            if tick is None:
                continue
            px = float(tick.bid if sig.side == 1 else tick.ask)
            if lt.best is None or sig.side * (px - lt.best) > 0:
                lt.best = px
                changed = True
            if not lt.tp1_done and (lt.tp1_target_volume is not None or sig.side * (px - sig.tp1) >= 0):
                changed |= self._take_tp1(engine, sig_id, lt, p)
            elif self._ratchet_on(lt):
                pos = next((x for x in self.positions() if x.id == sig_id), None)
                new_sl = self._ratchet(pos) if pos else None
                if new_sl is not None:
                    first = not lt.tp1_done and not lt.protected
                    confirmed = self.modify_sl(sig_id, new_sl)
                    if confirmed:
                        lt.protected = lt.protected or not lt.tp1_done
                        changed = True
                    if first and confirmed:
                        self._emit({"kind": "pre_be", "id": sig_id, "new_sl": new_sl, "setup": sig.setup,
                                       "side": sig.side})
        self._check_protection()
        if changed:
            self.state.book = {"day": engine.book.day, "realized_r": engine.book.realized_r,
                               "consecutive_losses": engine.book.consecutive_losses}
            self.state.save()
        if unresolved:
            raise RuntimeError("; ".join(unresolved))

    def _ratchet_on(self, lt: LiveTrade) -> bool:
        ex = self.p.exits
        return ex.post_trail_gap > 0 if lt.tp1_done else ex.pre_be != "off"

    def _recover_unknown(self, sig_id: str, lt: LiveTrade) -> None:
        """Recover accepted intents even when they finished while the process was down."""
        start = dt.datetime.fromtimestamp(lt.sig.ts / 1000, dt.timezone.utc) - dt.timedelta(days=1)
        end = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1)
        rows = self.mt5.history_orders_get(start, end)
        if rows is None:
            return
        want = _comment(sig_id, self.tag)
        matches = [o for o in rows if getattr(o, "symbol", None) == self.symbol
                   and self._ours(getattr(o, "magic", -1)) and getattr(o, "comment", "") == want]
        if len(matches) == 1:
            lt.order = int(matches[0].ticket)
            lt.send_state = "accepted"
            self.state.save()
        elif len(matches) > 1:
            raise RuntimeError(f"multiple broker orders for intent: {sig_id}")

    def _pending_terminal(self, lt: LiveTrade) -> bool:
        """Only a terminal unfilled order state can release reserved risk."""
        if not lt.order:
            return False
        rows = self.mt5.history_orders_get(ticket=lt.order)
        if rows is None:
            return False
        terminal = {self.mt5.ORDER_STATE_CANCELED, self.mt5.ORDER_STATE_EXPIRED,
                    self.mt5.ORDER_STATE_REJECTED}
        return any(o.state in terminal and float(getattr(o, "volume_current", 0.0))
                   >= float(getattr(o, "volume_initial", 0.0)) for o in rows)

    def _filled_and_gone(self, lt: LiveTrade) -> bool:
        """A pending that filled and closed between two polls: recover the fill from deal history."""
        if not lt.order:
            return False
        deals = list(self.mt5.history_deals_get(position=lt.order) or ())
        entry = next((d for d in deals if d.entry == self.mt5.DEAL_ENTRY_IN), None)
        if entry is None:
            return False
        lt.position = lt.order
        lt.fill_price = float(entry.price)
        lt.fill_ts = (int(entry.time_msc) - _server_offset_ms()) // self.tf_ms * self.tf_ms
        return True

    def _take_tp1(self, engine: "Engine", sig_id: str, lt: LiveTrade, p: Any) -> bool:
        if lt.tp1_target_volume is None:
            vol = min(lt.partial_lots, max(0.0, float(p.volume) - self.spec.volume_min))
            if vol < self.spec.volume_min - 1e-9:
                vol = 0.0
            lt.tp1_target_volume = round(float(p.volume) - vol, 8)
            self.state.save()
        target = lt.tp1_target_volume
        if float(p.volume) > target + 1e-8:
            if lt.tp1_close_requested and lt.tp1_close_order:
                history = self.mt5.history_orders_get(ticket=lt.tp1_close_order)
                terminal = {getattr(self.mt5, "ORDER_STATE_FILLED", 4), self.mt5.ORDER_STATE_CANCELED,
                            self.mt5.ORDER_STATE_EXPIRED, self.mt5.ORDER_STATE_REJECTED}
                if history and all(o.state in terminal for o in history):
                    lt.tp1_close_requested = False
                    self.state.save()
            if lt.tp1_close_requested:
                # Unknown/partial results require reconciliation, never another blind close.
                self._emit({"kind": "tp1_unresolved", "id": sig_id, "target_volume": target,
                            "current_volume": float(p.volume)})
                return False
            lt.tp1_close_order = 0
            lt.tp1_close_requested = True
            try:
                self.state.save()
            except Exception:
                lt.tp1_close_requested = False
                raise
            self._last_send_response = None
            self._close_not_sent = False
            self._market_close(p, round(float(p.volume) - target, 8), "partial_tp1", "tp1")
            response = self._last_send_response
            lt.tp1_close_order = int(getattr(response, "order", 0) or 0)
            outcome = classify_trade_result(getattr(response, "retcode", None),
                                            filling_mode=getattr(self, "_last_close_filling", None))
            terminal_response = outcome in ("completed", "partial_terminal", "rejected")
            self.state.save()
            if self._close_not_sent or terminal_response:
                # Completed/definitively rejected attempts may retry only the
                # remaining volume from a fresh snapshot. Unknown attempts stay latched.
                lt.tp1_close_requested = False
                self.state.save()
            self.refresh()
            p = self._position_of(sig_id)
            if p is None or float(p.volume) > target + 1e-8:
                return False
        lt.tp1_done = True
        lt.tp1_sl_pending = True
        self.state.save()
        self._protect_tp1(engine, sig_id, lt)
        return True

    def _protect_tp1(self, engine: "Engine", sig_id: str, lt: LiveTrade) -> None:
        pos = next((x for x in self.positions() if x.id == sig_id), None)
        if pos is None:
            return
        new_sl = engine.on_tp1(pos)
        confirmed = new_sl is None or self.modify_sl(sig_id, new_sl)
        if confirmed:
            lt.tp1_sl_pending = False
            self.state.save()
        self._emit({"kind": "tp1", "id": sig_id, "new_sl": new_sl if confirmed else None,
                    "setup": lt.sig.setup, "side": lt.sig.side, "closed_lots": lt.partial_lots})

    def _check_protection(self) -> None:
        """Report our-magic positions the state does not know, and positions without a stop (once each)."""
        known = {lt.position for lt in self.state.trades.values() if lt.position}
        for p in self._positions:
            if not self._own_comment(p.comment):
                continue
            ticket = int(p.ticket)
            if ticket in self._reported:
                continue
            sig_id = _parse_comment(p.comment)
            if ticket not in known and sig_id not in self.state.trades:
                self._reported.add(ticket)
                self._emit({"kind": "unmanaged", "ticket": ticket, "volume": float(p.volume), "comment": p.comment})
            elif not p.sl:
                self._reported.add(ticket)
                self._emit({"kind": "no_sl", "ticket": ticket, "id": sig_id})

    def _closed_trade(self, sig_id: str, lt: LiveTrade) -> Trade | None:
        mt5 = self.mt5
        deals = list(mt5.history_deals_get(position=lt.position) or ()) if lt.position else []
        if not deals:
            return None
        sig = lt.sig
        exits = [d for d in deals if d.entry in (mt5.DEAL_ENTRY_OUT, mt5.DEAL_ENTRY_OUT_BY)]
        entered = sum(float(d.volume) for d in deals if d.entry == mt5.DEAL_ENTRY_IN)
        exited = sum(float(d.volume) for d in exits)
        if not exits or entered <= 0 or exited + 1e-8 < entered:
            return None
        money = sum(float(d.profit) + float(d.commission) + float(d.swap) + float(getattr(d, "fee", 0.0)) for d in deals)
        lots = sum(float(d.volume) for d in deals if d.entry == mt5.DEAL_ENTRY_IN) or lt.lots
        risk_money = abs(float(lt.fill_price) - float(lt.init_sl)) * lots * self.spec.money_per_price_per_lot
        exit_vol = sum(float(d.volume) for d in exits) or 1.0
        exit_avg = sum(float(d.price) * float(d.volume) for d in exits) / exit_vol if exits else float(lt.fill_price)
        reasons = {mt5.DEAL_REASON_SL: "sl", mt5.DEAL_REASON_TP: "tp"}
        last = max(exits, key=lambda d: d.time_msc) if exits else None
        reason = reasons.get(getattr(last, "reason", None), "other") if last else "other"
        if lt.tp1_done and reason == "sl":
            near_entry = abs(float(last.price) - float(lt.fill_price)) <= 0.2 * abs(float(lt.fill_price) - float(lt.init_sl))
            reason = "tp1+be" if near_entry else "tp1+trail"
        elif lt.tp1_done:
            reason = "tp1+" + reason
        elif lt.protected and reason == "sl":
            reason = "pre_be"
        return Trade(
            trade_id=sig_id, signal_id=sig_id, setup=sig.setup, side=sig.side, signal_ts=sig.ts,
            entry_ts=int(lt.fill_ts or 0), exit_ts=(int(last.time_msc) - _server_offset_ms()) if last else int(time.time() * 1000),
            entry=float(lt.fill_price), init_sl=float(lt.init_sl), exit_price=exit_avg,
            r=money / risk_money if risk_money > 0 else 0.0, mae_r=0.0, mfe_r=0.0, bars_held=0,
            exit_reason=reason, regime=str(sig.meta.get("regime", "")), zone_id=sig.zone_id,
            meta={**sig.meta, "money": round(money, 2), "lots": lots},
        )
