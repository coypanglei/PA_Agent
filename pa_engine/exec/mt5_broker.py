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

import logging
import time
from dataclasses import asdict
from typing import TYPE_CHECKING, Any, Callable

from pa_engine.config import Params
from pa_engine.core.types import Leg, Position, Signal, Trade
from pa_engine.data.server_time import utc_ms_to_server_ms
from pa_engine.data.store import SymbolSpec
from pa_engine.engine.state_store import EngineState, LiveTrade
from pa_engine.exec.rules import ratchet_sl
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
    def _ours(self, magic: int) -> bool:
        return self.magic_base <= int(magic) < self.magic_base + 100

    def refresh(self) -> None:
        mt5 = self.mt5
        self._orders = [o for o in (mt5.orders_get(symbol=self.symbol) or ()) if self._ours(o.magic)]
        self._positions = [p for p in (mt5.positions_get(symbol=self.symbol) or ()) if self._ours(p.magic)]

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

    def _send(self, req: dict, what: str) -> Any:
        if self.dry:
            self.on_event({"kind": "dry_send", "what": what, "req": {k: v for k, v in req.items() if k != "type_filling"}})
            return None
        res = self.mt5.order_send(req)
        ok = res is not None and res.retcode in (self.mt5.TRADE_RETCODE_DONE, self.mt5.TRADE_RETCODE_PLACED)
        self.on_event({"kind": "order_send", "what": what, "ok": ok,
                       "retcode": getattr(res, "retcode", None), "comment": getattr(res, "comment", None),
                       "order": getattr(res, "order", None), "req_comment": req.get("comment")})
        if not ok:
            logger.warning("%s failed: %s %s", what, getattr(res, "retcode", None), self.mt5.last_error())
            return None
        return res

    def _market_close(self, p: Any, volume: float, what: str, tag: str) -> bool:
        mt5 = self.mt5
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None:
            return False
        is_buy = p.type == mt5.POSITION_TYPE_BUY
        return self._send({
            "action": mt5.TRADE_ACTION_DEAL, "symbol": self.symbol, "volume": float(volume),
            "type": mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY, "position": int(p.ticket),
            "price": float(tick.bid if is_buy else tick.ask), "deviation": self.deviation,
            "magic": int(p.magic), "comment": f"pe:close:{tag[:8]}", "type_filling": self._filling(),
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
            if self._order_of(sig_id) is not None or lt.order:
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
        mt5 = self.mt5
        acct = mt5.account_info()
        tick = mt5.symbol_info_tick(self.symbol)
        if acct is None or tick is None:
            self.on_event({"kind": "place_skip", "id": sig.id, "why": "no account/tick"})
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
            self.on_event({"kind": "place_skip", "id": sig.id, "why": why})
            return False
        through = (sig.side == 1 and tick.ask >= sig.entry) or (sig.side == -1 and tick.bid <= sig.entry)
        market = sig.entry_type == "market" or (sig.entry_type == "stop" and through)
        if sig.entry_type == "limit" and ((sig.side == 1 and tick.ask <= sig.entry) or (sig.side == -1 and tick.bid >= sig.entry)):
            market = True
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
        res = self._send(req, f"place {'market' if market else 'pending'}")
        if res is None and not self.dry:
            return False
        self.state.trades[sig.id] = LiveTrade(signal=asdict(sig), lots=float(lots), partial_lots=float(partial),
                                              order=int(getattr(res, "order", 0) or 0), init_sl=sig.stop)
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
        o = self._order_of(sig_id)
        if o is not None:
            self._send({"action": self.mt5.TRADE_ACTION_REMOVE, "order": int(o.ticket)}, f"cancel {reason}")
        lt = self.state.trades.get(sig_id)
        if lt is not None and lt.fill_price is None:
            del self.state.trades[sig_id]
            self.state.save()

    def modify_sl(self, pos_id: str, sl: float) -> None:
        tick = self.spec.tick_size
        sl = round(round(sl / tick) * tick, 8)
        p = self._position_of(pos_id)
        if p is None:
            return
        side = 1 if p.type == self.mt5.POSITION_TYPE_BUY else -1
        info, t = self.mt5.symbol_info(self.symbol), self.mt5.symbol_info_tick(self.symbol)
        if info is not None and t is not None:
            px = float(t.bid if side == 1 else t.ask)
            gap = (int(info.trade_stops_level) + 1) * float(info.point)
            if side * (px - sl) < gap:
                sl = round(round((px - side * gap) / tick) * tick, 8)
        if p.sl and side * (sl - float(p.sl)) <= 0:
            return
        self._send({"action": self.mt5.TRADE_ACTION_SLTP, "position": int(p.ticket), "symbol": self.symbol,
                    "sl": float(sl), "tp": float(p.tp)}, "modify_sl")

    def close_position(self, pos_id: str, reason: str) -> None:
        p = self._position_of(pos_id)
        if p is not None:
            self._market_close(p, float(p.volume), f"close {reason}", reason)

    # ---- lifecycle sync (fill, TP1 partial -> breakeven, close) -------------
    def sync(self, engine: "Engine") -> None:
        self.refresh()
        changed = False
        tick = self.mt5.symbol_info_tick(self.symbol)
        for sig_id, lt in list(self.state.trades.items()):
            p = self._position_of(sig_id)
            sig = lt.sig
            if lt.fill_price is None:
                if p is not None:
                    lt.position = int(p.ticket)
                    lt.fill_price = float(p.price_open)
                    lt.fill_ts = (int(p.time_msc) - _server_offset_ms()) // self.tf_ms * self.tf_ms
                    lt.init_sl = float(p.sl or lt.init_sl or sig.stop)
                    changed = True
                    self.on_event({"kind": "filled", "id": sig_id, "price": lt.fill_price, "setup": sig.setup,
                                   "side": sig.side, "sl": lt.init_sl, "tp1": sig.tp1, "tp_remote": sig.tp_remote,
                                   "lots": float(p.volume), "partial_lots": lt.partial_lots})
                elif self._order_of(sig_id) is None and not self.dry:
                    if self._filled_and_gone(lt):
                        changed = True
                    else:
                        del self.state.trades[sig_id]
                        changed = True
                        self.on_event({"kind": "pending_gone", "id": sig_id})
                        continue
            if lt.fill_price is None:
                continue
            if p is None:
                trade = self._closed_trade(sig_id, lt)
                del self.state.trades[sig_id]
                changed = True
                if trade is not None:
                    engine.on_trade_closed(trade)
                    self.on_event({"kind": "closed", "id": sig_id, "r": round(trade.r, 3), "reason": trade.exit_reason,
                                   "trade": asdict(trade)})
                elif not self.dry:
                    self.on_event({"kind": "closed_untracked", "id": sig_id})
                continue
            if tick is None:
                continue
            px = float(tick.bid if sig.side == 1 else tick.ask)
            if lt.best is None or sig.side * (px - lt.best) > 0:
                lt.best = px
                changed = True
            if not lt.tp1_done and sig.side * (px - sig.tp1) >= 0:
                changed |= self._take_tp1(engine, sig_id, lt, p)
            elif self._ratchet_on(lt):
                pos = next((x for x in self.positions() if x.id == sig_id), None)
                new_sl = ratchet_sl(pos, self.p.exits) if pos else None
                if new_sl is not None:
                    first = not lt.tp1_done and not lt.protected
                    lt.protected = lt.protected or not lt.tp1_done
                    changed = True
                    self.modify_sl(sig_id, new_sl)
                    if first:
                        self.on_event({"kind": "pre_be", "id": sig_id, "new_sl": new_sl, "setup": sig.setup,
                                       "side": sig.side})
        self._check_protection()
        if changed:
            self.state.book = {"day": engine.book.day, "realized_r": engine.book.realized_r,
                               "consecutive_losses": engine.book.consecutive_losses}
            self.state.save()

    def _ratchet_on(self, lt: LiveTrade) -> bool:
        ex = self.p.exits
        return ex.post_trail_gap > 0 if lt.tp1_done else ex.pre_be != "off"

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
        if lt.partial_lots > 0:
            vol = min(lt.partial_lots, float(p.volume) - self.spec.volume_min)
            if vol >= self.spec.volume_min - 1e-9 and not self._market_close(p, round(vol, 8), "partial_tp1", "tp1"):
                return False
        lt.tp1_done = True
        self.refresh()
        pos = next((x for x in self.positions() if x.id == sig_id), None)
        new_sl = engine.on_tp1(pos) if pos else None
        self.on_event({"kind": "tp1", "id": sig_id, "new_sl": new_sl, "setup": lt.sig.setup, "side": lt.sig.side,
                       "closed_lots": lt.partial_lots})
        if new_sl is not None:
            self.modify_sl(sig_id, new_sl)
        return True

    def _check_protection(self) -> None:
        """Report our-magic positions the state does not know, and positions without a stop (once each)."""
        known = {lt.position for lt in self.state.trades.values() if lt.position}
        for p in self._positions:
            ticket = int(p.ticket)
            if ticket in self._reported:
                continue
            sig_id = _parse_comment(p.comment)
            if ticket not in known and sig_id not in self.state.trades:
                self._reported.add(ticket)
                self.on_event({"kind": "unmanaged", "ticket": ticket, "volume": float(p.volume), "comment": p.comment})
            elif not p.sl:
                self._reported.add(ticket)
                self.on_event({"kind": "no_sl", "ticket": ticket, "id": sig_id})

    def _closed_trade(self, sig_id: str, lt: LiveTrade) -> Trade | None:
        mt5 = self.mt5
        deals = list(mt5.history_deals_get(position=lt.position) or ()) if lt.position else []
        if not deals:
            return None
        sig = lt.sig
        exits = [d for d in deals if d.entry in (mt5.DEAL_ENTRY_OUT, mt5.DEAL_ENTRY_OUT_BY)]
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
