"""Simulated broker over bid OHLC bars.

Intrabar order of events is unknown on OHLC data, so every ambiguity resolves
against us: on the fill sub-bar only the stop is checked (no target), and when
stop and target are both inside one sub-bar the stop wins. If M1 bars are
supplied, each execution bar is replayed as its M1 sub-bars, which shrinks the
ambiguity to one minute.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from pa_engine.config import Params
from pa_engine.core.ids import stable_id
from pa_engine.core.types import BarFrame, Leg, Position, Signal, Trade
from pa_engine.data.store import SymbolSpec
from pa_engine.exec.rules import build_legs, ratchet_sl
from pa_engine.features.compute import Features
from pa_engine.risk.sizing import size_lots

if TYPE_CHECKING:
    from pa_engine.engine.core import Engine


@dataclass
class _Sub:
    open: float
    high: float
    low: float
    close: float
    spread: float


class SimBroker:
    """``spec`` + ``equity`` turn on live-style sizing: ``quote`` sizes each order on the
    realised equity (compounding unless ``compound=False``), and the TP1 leg uses the
    lots that can actually be split off instead of the nominal ``tp1_frac``."""

    def __init__(self, params: Params, bars: BarFrame, f: Features, m1: BarFrame | None = None, *,
                 spec: SymbolSpec | None = None, equity: float | None = None, compound: bool = True):
        self.p = params
        self.bars = bars
        self.f = f
        self.m1 = m1
        self.spec = spec
        self.start_equity = equity
        self.equity = equity
        self.compound = compound
        self.engine: "Engine | None" = None
        self._pending: dict[str, Signal] = {}
        self._positions: dict[str, Position] = {}
        self.trades: list[Trade] = []
        self.cancelled: list[tuple[str, str]] = []
        self.m1_bars_used = 0
        self.exec_bars_seen = 0
        self._i = 0

    # ---- Broker protocol ----------------------------------------------
    def pending(self) -> list[Signal]:
        return list(self._pending.values())

    def positions(self) -> list[Position]:
        return list(self._positions.values())

    def quote(self, sig: Signal) -> tuple[float, str | None]:
        """(risk in R units, reject reason) for ``sig`` at the current equity; stores lots on ``sig.meta``."""
        if self.spec is None or self.equity is None:
            return 1.0, None
        rp = self.p.risk
        base = self.equity if self.compound else self.start_equity
        # Risk multiplier: an explicit meta value wins; otherwise the PA sizing rule
        # (course p03 #10 / p35 / p46) is applied when the params enable it.
        mult = float(sig.meta.get('risk_mult', 0.0) or 0.0)
        if mult <= 0.0:
            aicfg = getattr(self.p.risk, 'always_in_sizing', None)
            if aicfg is not None and getattr(aicfg, 'enabled', False):
                feats = sig.meta.get('features') or {}
                ai = int(feats.get('always_in', 0) or 0)
                if ai == 0:
                    mult = float(aicfg.neutral_mult)
                elif ai == sig.side:
                    mult = float(aicfg.with_mult)
                else:
                    mult = float(aicfg.against_mult)
        if mult <= 0.0:
            cfg = getattr(self.p.risk, 'pa_sizing', None)
            if cfg is not None and getattr(cfg, 'enabled', False):
                from pa_engine.risk.pa_sizing import pa_risk_mult
                feats = sig.meta.get('features') or {}
                if isinstance(feats, dict) and feats:
                    mult = pa_risk_mult(feats, sig.side,
                                        min_mult=float(cfg.min_mult),
                                        max_mult=float(cfg.max_mult))
                else:
                    mult = 1.0
            else:
                mult = 1.0
        lots, partial, why = size_lots(self.spec, equity=base, risk_pct=rp.risk_pct * mult,
                                       stop_distance=sig.risk,
                                       tp1_frac=self.p.exits.tp1_frac, max_overshoot=rp.max_risk_overshoot_ratio)
        if why:
            return 0.0, why
        sig.meta["lots"], sig.meta["partial_lots"] = lots, partial
        return lots * sig.risk * self.spec.money_per_price_per_lot / base * 100.0 / rp.risk_pct, None

    def place(self, sig: Signal) -> bool:
        self._pending[sig.id] = sig
        return True

    def cancel(self, sig_id: str, reason: str) -> None:
        if self._pending.pop(sig_id, None) is not None:
            self.cancelled.append((sig_id, reason))

    def modify_sl(self, pos_id: str, sl: float) -> None:
        pos = self._positions.get(pos_id)
        if pos is not None and pos.side * (sl - pos.sl) > 0:
            pos.sl = sl

    def close_position(self, pos_id: str, reason: str) -> None:
        pos = self._positions.get(pos_id)
        if pos is None:
            return
        i = self._i
        bid = float(self.bars.close[i])
        price = bid if pos.side == 1 else bid + self._spread(float(self.bars.spread[i]))
        self._close_open_legs(pos, price, i, reason)

    # ---- simulation ------------------------------------------------------
    def _spread(self, s: float) -> float:
        return (s if s > 0 else self.p.costs.default_spread) + self.p.costs.spread_add

    def _subs(self, i: int) -> list[_Sub]:
        b = self.bars
        if self.m1 is not None and len(self.m1):
            t0 = int(b.ts[i])
            a = int(np.searchsorted(self.m1.ts, t0, side="left"))
            z = int(np.searchsorted(self.m1.ts, t0 + b.tf_ms, side="left"))
            if z - a >= max(1, b.tf_ms // 60_000 // 2):
                m = self.m1
                self.m1_bars_used += 1
                return [
                    _Sub(float(m.open[k]), float(m.high[k]), float(m.low[k]), float(m.close[k]), self._spread(float(m.spread[k])))
                    for k in range(a, z)
                ]
        return [_Sub(float(b.open[i]), float(b.high[i]), float(b.low[i]), float(b.close[i]), self._spread(float(b.spread[i])))]

    def process_bar(self, i: int) -> None:
        """Run intrabar events for bar i (orders placed at earlier closes)."""
        self._i = i
        self.exec_bars_seen += 1
        if not self._pending and not self._positions:
            return
        slip = self.p.costs.slippage_atr * float(self.f.atr[max(i - 1, 0)])
        for sub in self._subs(i):
            fresh = self._fill_pendings(sub, i, slip)
            for pos in list(self._positions.values()):
                self._step_position(pos, sub, i, slip, fresh=pos.id in fresh)

    def _fill_pendings(self, sub: _Sub, i: int, slip: float) -> set[str]:
        fresh: set[str] = set()
        for sig in list(self._pending.values()):
            t = int(self.bars.ts[i])
            if t < sig.ts or t >= sig.expires_ts:
                continue
            ask_h, ask_l = sub.high + sub.spread, sub.low + sub.spread
            px = None
            if sig.side == 1:
                if sig.entry_type == "stop" and ask_h >= sig.entry:
                    px = max(sig.entry, sub.open + sub.spread) + slip
                elif sig.entry_type == "limit" and ask_l <= sig.entry:
                    px = min(sig.entry, sub.open + sub.spread)
                elif sig.entry_type == "market":
                    px = sub.open + sub.spread + slip
            else:
                if sig.entry_type == "stop" and sub.low <= sig.entry:
                    px = min(sig.entry, sub.open) - slip
                elif sig.entry_type == "limit" and sub.high >= sig.entry:
                    px = max(sig.entry, sub.open)
                elif sig.entry_type == "market":
                    px = sub.open - slip
            if px is None:
                continue
            del self._pending[sig.id]
            ex = self.p.exits
            # Stage targets must match the signal's own tp1/tp_remote (built off sig.entry),
            # so a fill with slippage does not shift the ladder.
            legs = build_legs(sig.entry, sig.side, abs(sig.entry - sig.stop), sig.tp_remote, ex)
            lots = float(sig.meta.get("lots") or 0.0)
            if lots > 0 and len(legs) == 2:
                # Live closes partial_lots at TP1 (0 when the order is too small to split)
                # and still moves the stop there, so keep the TP1 leg at the real fraction.
                legs[0].frac = float(sig.meta.get("partial_lots") or 0.0) / lots
                legs[1].frac = 1.0 - legs[0].frac
            pos = Position(
                id=stable_id("pos", sig.id),
                signal=sig,
                side=sig.side,
                fill_price=px,
                fill_idx=i,
                fill_ts=int(self.bars.ts[i]),
                sl=sig.stop,
                init_sl=sig.stop,
                legs=legs,
                best=px,
                worst=px,
            )
            self._positions[pos.id] = pos
            fresh.add(pos.id)
        return fresh

    def _step_position(self, pos: Position, sub: _Sub, i: int, slip: float, *, fresh: bool) -> None:
        side = pos.side
        # Prices the position is exposed to: bid for longs, ask for shorts.
        hi = sub.high if side == 1 else sub.high + sub.spread
        lo = sub.low if side == 1 else sub.low + sub.spread
        op = sub.open if side == 1 else sub.open + sub.spread
        fav, adv = (hi, lo) if side == 1 else (lo, hi)
        stopped = (lo <= pos.sl) if side == 1 else (hi >= pos.sl)
        if stopped:
            gap_px = min(pos.sl, op) if side == 1 else max(pos.sl, op)
            pos.worst = adv if side * (adv - pos.worst) < 0 else pos.worst
            if pos.tp1_done:
                reason = "be" if abs(pos.sl - pos.fill_price) < 1e-9 else "trail"
            else:
                reason = "pre_be" if pos.protected else "sl"
            self._close_open_legs(pos, gap_px - side * slip, i, reason)
            return
        if side * (fav - pos.best) > 0:
            pos.best = fav
        if side * (adv - pos.worst) < 0:
            pos.worst = adv
        if fresh:
            return
        if int(getattr(self.p.exits, "trail_gap_atr_scale", 0) or 0) > 0:
            from pa_engine.exec.rules import ratchet_sl_scaled
            new_sl = ratchet_sl_scaled(pos, self.p.exits, self.f, i)
        else:
            new_sl = ratchet_sl(pos, self.p.exits)
        if new_sl is not None:
            pos.protected = pos.protected or not pos.tp1_done
            self.modify_sl(pos.id, new_sl)
        for k, leg in enumerate(pos.legs):
            if leg.closed:
                continue
            if side * (fav - leg.tp) >= 0:
                leg.closed, leg.exit_price, leg.exit_idx = True, leg.tp, i
                leg.exit_reason = "tp1" if (k == 0 and len(pos.legs) > 1) else "tp"
                if leg.exit_reason == "tp1":
                    pos.tp1_done = True
                    new_sl = self.engine.on_tp1(pos) if self.engine else None
                    if new_sl is not None:
                        self.modify_sl(pos.id, new_sl)
        if all(leg.closed for leg in pos.legs):
            self._finish(pos, i)

    def _close_open_legs(self, pos: Position, price: float, i: int, reason: str) -> None:
        for leg in pos.legs:
            if not leg.closed:
                leg.closed, leg.exit_price, leg.exit_idx, leg.exit_reason = True, price, i, reason
        self._finish(pos, i)

    def _finish(self, pos: Position, i: int) -> None:
        self._positions.pop(pos.id, None)
        risk = max(pos.init_risk, 1e-12)
        pnl = sum(leg.frac * (leg.exit_price - pos.fill_price) * pos.side for leg in pos.legs)
        exit_avg = sum(leg.frac * leg.exit_price for leg in pos.legs) / sum(leg.frac for leg in pos.legs)
        last = pos.legs[-1].exit_reason or "?"
        sig = pos.signal
        lots = float(sig.meta.get("lots") or 0.0)
        if self.equity is not None and self.spec is not None and lots > 0:
            self.equity += pnl * lots * self.spec.money_per_price_per_lot
        trade = Trade(
            trade_id=pos.id,
            signal_id=sig.id,
            setup=sig.setup,
            side=pos.side,
            signal_ts=sig.ts,
            entry_ts=pos.fill_ts,
            exit_ts=int(self.bars.ts[i]) + self.bars.tf_ms,
            entry=pos.fill_price,
            init_sl=pos.init_sl,
            exit_price=exit_avg,
            r=pnl / risk,
            mae_r=pos.side * (pos.worst - pos.fill_price) / risk,
            mfe_r=pos.side * (pos.best - pos.fill_price) / risk,
            bars_held=i - pos.fill_idx + 1,
            exit_reason=("tp1+" + last) if pos.tp1_done and last != "tp1" else last,
            regime=str(sig.meta.get("regime", "")),
            zone_id=sig.zone_id,
            meta={**sig.meta, "tp1": sig.tp1, "tp_remote": sig.tp_remote,
                  "legs": [{"frac": leg.frac, "exit": leg.exit_price, "reason": leg.exit_reason} for leg in pos.legs]},
        )
        self.trades.append(trade)
        if self.engine is not None:
            self.engine.on_trade_closed(trade)
