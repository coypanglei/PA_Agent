"""MT5 implementation of the Broker protocol.

Every signal becomes up to two broker orders sharing entry and SL:
leg 1 with TP = tp1 and leg 2 with TP = tp_remote. Both targets and the stop
live at the broker, so a crashed engine still leaves fully protected trades;
the engine only adds breakeven after TP1 and trailing for leg 2.

Orders are tagged ``comment = "pe:<signal_id>:<leg>"`` and magic in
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
from pa_engine.risk.sizing import split_lots

if TYPE_CHECKING:
    from pa_engine.engine.core import Engine

logger = logging.getLogger(__name__)

SETUP_CODE = {"trend_pullback": 1, "range_fade": 2, "failed_breakout": 3, "breakout_retest": 4}


def _comment(sig_id: str, leg: int) -> str:
    return f"pe:{sig_id}:{leg}"


def _parse_comment(comment: str) -> tuple[str, int] | None:
    parts = (comment or "").split(":")
    if len(parts) == 3 and parts[0] == "pe":
        try:
            return parts[1], int(parts[2])
        except ValueError:
            return None
    return None


class Mt5Broker:
    def __init__(
        self,
        params: Params,
        spec: SymbolSpec,
        state: EngineState,
        *,
        magic_base: int = 20270000,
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

    def _orders_of(self, sig_id: str) -> list[Any]:
        return [o for o in self._orders if (_parse_comment(o.comment) or ("",))[0] == sig_id]

    def _positions_of(self, sig_id: str) -> list[Any]:
        out = []
        for p in self._positions:
            parsed = _parse_comment(p.comment)
            if parsed and parsed[0] == sig_id:
                out.append(p)
            elif any(int(p.ticket) == leg.get("position") or int(p.identifier) == leg.get("order")
                     for leg in self.state.trades.get(sig_id, LiveTrade({}, [])).legs):
                out.append(p)
        return out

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

    # ---- Broker protocol ----------------------------------------------------
    def pending(self) -> list[Signal]:
        out = []
        for sig_id, lt in self.state.trades.items():
            if lt.fill_price is None and self._orders_of(sig_id):
                out.append(lt.sig)
        return out

    def positions(self) -> list[Position]:
        out = []
        for sig_id, lt in self.state.trades.items():
            if lt.fill_price is None:
                continue
            open_pos = self._positions_of(sig_id)
            if not open_pos:
                continue
            sig = lt.sig
            open_legs = {(_parse_comment(p.comment) or ("", 0))[1] for p in open_pos}
            total = sum(leg["lots"] for leg in lt.legs) or 1.0
            legs = [Leg(frac=leg["lots"] / total, tp=leg["tp"], closed=leg["leg"] not in open_legs) for leg in lt.legs]
            sl = float(open_pos[0].sl) if open_pos[0].sl else float(lt.init_sl or sig.stop)
            best = lt.best if lt.best is not None else lt.fill_price
            out.append(Position(
                id=sig_id, signal=sig, side=sig.side, fill_price=float(lt.fill_price), fill_idx=-1,
                fill_ts=int(lt.fill_ts or 0), sl=sl, init_sl=float(lt.init_sl or sig.stop), legs=legs,
                tp1_done=lt.tp1_done, best=float(best), worst=float(best),
            ))
        return out

    def place(self, sig: Signal) -> bool:
        mt5 = self.mt5
        acct = mt5.account_info()
        tick = mt5.symbol_info_tick(self.symbol)
        if acct is None or tick is None:
            self.on_event({"kind": "place_skip", "id": sig.id, "why": "no account/tick"})
            return False
        lots, why = split_lots(self.spec, equity=float(acct.equity), risk_pct=self.p.risk.risk_pct,
                               stop_distance=sig.risk, tp1_frac=self.p.exits.tp1_frac,
                               max_overshoot=self.p.risk.max_risk_overshoot_ratio)
        if why:
            self.on_event({"kind": "place_skip", "id": sig.id, "why": why})
            return False
        through = (sig.side == 1 and tick.ask >= sig.entry) or (sig.side == -1 and tick.bid <= sig.entry)
        market = sig.entry_type == "market" or (sig.entry_type == "stop" and through)
        if sig.entry_type == "limit" and ((sig.side == 1 and tick.ask <= sig.entry) or (sig.side == -1 and tick.bid >= sig.entry)):
            market = True
        legs = []
        for leg_no, (vol, tp) in enumerate(zip(lots, (sig.tp1, sig.tp_remote)), start=1):
            if vol <= 0:
                continue
            req = {
                "symbol": self.symbol, "volume": float(vol), "sl": float(sig.stop), "tp": float(tp),
                "deviation": self.deviation, "magic": self.magic_base + SETUP_CODE.get(sig.setup, 99),
                "comment": _comment(sig.id, leg_no), "type_filling": self._filling(),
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
            res = self._send(req, f"place leg{leg_no} {'market' if market else 'pending'}")
            if res is None and not self.dry:
                continue
            legs.append({"leg": leg_no, "lots": float(vol), "tp": float(tp),
                         "order": int(getattr(res, "order", 0) or 0), "position": None})
        if not legs:
            return False
        if 1 not in {leg["leg"] for leg in legs}:
            legs = [dict(leg, leg=2) for leg in legs]
        self.state.trades[sig.id] = LiveTrade(signal=asdict(sig), legs=legs, init_sl=sig.stop)
        self.state.save()
        return True

    def cancel(self, sig_id: str, reason: str) -> None:
        for o in self._orders_of(sig_id):
            self._send({"action": self.mt5.TRADE_ACTION_REMOVE, "order": int(o.ticket)}, f"cancel {reason}")
        lt = self.state.trades.get(sig_id)
        if lt is not None and lt.fill_price is None:
            del self.state.trades[sig_id]
            self.state.save()

    def modify_sl(self, pos_id: str, sl: float) -> None:
        tick = self.spec.tick_size
        sl = round(round(sl / tick) * tick, 8)
        for p in self._positions_of(pos_id):
            side = 1 if p.type == self.mt5.POSITION_TYPE_BUY else -1
            if p.sl and side * (sl - float(p.sl)) <= 0:
                continue
            self._send({"action": self.mt5.TRADE_ACTION_SLTP, "position": int(p.ticket), "symbol": self.symbol,
                        "sl": float(sl), "tp": float(p.tp)}, "modify_sl")

    def close_position(self, pos_id: str, reason: str) -> None:
        mt5 = self.mt5
        tick = mt5.symbol_info_tick(self.symbol)
        for p in self._positions_of(pos_id):
            is_buy = p.type == mt5.POSITION_TYPE_BUY
            self._send({
                "action": mt5.TRADE_ACTION_DEAL, "symbol": self.symbol, "volume": float(p.volume),
                "type": mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY, "position": int(p.ticket),
                "price": float(tick.bid if is_buy else tick.ask), "deviation": self.deviation,
                "magic": int(p.magic), "comment": f"pe:close:{reason[:8]}", "type_filling": self._filling(),
            }, f"close {reason}")

    # ---- lifecycle sync (fills, TP1 -> breakeven, closed trades) ------------
    def sync(self, engine: "Engine") -> None:
        self.refresh()
        changed = False
        for sig_id, lt in list(self.state.trades.items()):
            open_pos = self._positions_of(sig_id)
            orders = self._orders_of(sig_id)
            if lt.fill_price is None:
                if open_pos:
                    first = min(open_pos, key=lambda p: p.time_msc)
                    lt.fill_price = float(sum(p.price_open * p.volume for p in open_pos) / sum(p.volume for p in open_pos))
                    utc_ms = int(first.time_msc) - (utc_ms_to_server_ms(int(time.time() * 1000)) - int(time.time() * 1000))
                    lt.fill_ts = utc_ms - utc_ms % self.tf_ms
                    lt.init_sl = float(first.sl or lt.init_sl or lt.sig.stop)
                    changed = True
                    sig = lt.sig
                    self.on_event({"kind": "filled", "id": sig_id, "price": lt.fill_price, "setup": sig.setup,
                                   "side": sig.side, "sl": lt.init_sl, "tp1": sig.tp1, "tp_remote": sig.tp_remote,
                                   "lots": round(sum(float(p.volume) for p in open_pos), 2)})
                elif not orders and not self.dry:
                    del self.state.trades[sig_id]
                    changed = True
                    self.on_event({"kind": "pending_gone", "id": sig_id})
                    continue
            for p in open_pos:
                if int(p.ticket) not in lt.seen_positions:
                    lt.seen_positions.append(int(p.ticket))
                    parsed = _parse_comment(p.comment)
                    for leg in lt.legs:
                        if parsed and leg["leg"] == parsed[1]:
                            leg["position"] = int(p.ticket)
                    changed = True
            if lt.fill_price is None:
                continue
            tick = self.mt5.symbol_info_tick(self.symbol)
            if tick is not None:
                px = float(tick.bid if lt.sig.side == 1 else tick.ask)
                if lt.best is None or lt.sig.side * (px - lt.best) > 0:
                    lt.best = px
            open_legs = {(_parse_comment(p.comment) or ("", 0))[1] for p in open_pos}
            has_leg1 = any(leg["leg"] == 1 for leg in lt.legs)
            if has_leg1 and not lt.tp1_done and 1 not in open_legs and 2 in open_legs:
                lt.tp1_done = True
                changed = True
                pos = next((x for x in self.positions() if x.id == sig_id), None)
                new_sl = engine.on_tp1(pos) if pos else None
                self.on_event({"kind": "tp1", "id": sig_id, "new_sl": new_sl, "setup": lt.sig.setup, "side": lt.sig.side})
                if new_sl is not None:
                    self.modify_sl(sig_id, new_sl)
            if not open_pos and not orders:
                trade = self._closed_trade(sig_id, lt)
                del self.state.trades[sig_id]
                changed = True
                if trade is not None:
                    engine.on_trade_closed(trade)
                    self.on_event({"kind": "closed", "id": sig_id, "r": round(trade.r, 3), "reason": trade.exit_reason,
                                   "trade": asdict(trade)})
                elif not self.dry:
                    self.on_event({"kind": "closed_untracked", "id": sig_id})
        self._check_protection()
        if changed:
            self.state.book = {"day": engine.book.day, "realized_r": engine.book.realized_r,
                               "consecutive_losses": engine.book.consecutive_losses}
            self.state.save()

    def _check_protection(self) -> None:
        """Report our-magic positions the state does not know, and positions without a stop (once each)."""
        known = {t for lt in self.state.trades.values() for t in lt.seen_positions}
        known |= {leg["position"] for lt in self.state.trades.values() for leg in lt.legs if leg.get("position")}
        for p in self._positions:
            ticket = int(p.ticket)
            if ticket in self._reported:
                continue
            parsed = _parse_comment(p.comment)
            if ticket not in known and not (parsed and parsed[0] in self.state.trades):
                self._reported.add(ticket)
                self.on_event({"kind": "unmanaged", "ticket": ticket, "volume": float(p.volume), "comment": p.comment})
            elif not p.sl:
                self._reported.add(ticket)
                self.on_event({"kind": "no_sl", "ticket": ticket, "id": parsed[0] if parsed else None})

    def _closed_trade(self, sig_id: str, lt: LiveTrade) -> Trade | None:
        mt5 = self.mt5
        deals = []
        for ticket in lt.seen_positions:
            deals += list(mt5.history_deals_get(position=ticket) or ())
        if not deals:
            return None
        sig = lt.sig
        exits = [d for d in deals if d.entry in (mt5.DEAL_ENTRY_OUT, mt5.DEAL_ENTRY_OUT_BY)]
        money = sum(float(d.profit) + float(d.commission) + float(d.swap) + float(getattr(d, "fee", 0.0)) for d in deals)
        lots = sum(float(d.volume) for d in deals if d.entry == mt5.DEAL_ENTRY_IN) or sum(leg["lots"] for leg in lt.legs)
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
        offset = utc_ms_to_server_ms(int(time.time() * 1000)) - int(time.time() * 1000)
        return Trade(
            trade_id=sig_id, signal_id=sig_id, setup=sig.setup, side=sig.side, signal_ts=sig.ts,
            entry_ts=int(lt.fill_ts or 0), exit_ts=(int(last.time_msc) - offset) if last else int(time.time() * 1000),
            entry=float(lt.fill_price), init_sl=float(lt.init_sl), exit_price=exit_avg,
            r=money / risk_money if risk_money > 0 else 0.0, mae_r=0.0, mfe_r=0.0, bars_held=0,
            exit_reason=reason, regime=str(sig.meta.get("regime", "")), zone_id=sig.zone_id,
            meta={"money": round(money, 2), "lots": lots},
        )
