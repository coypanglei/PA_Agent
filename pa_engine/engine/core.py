"""Broker-agnostic engine: one ``on_bar_close`` call per closed bar.

The backtest runner and the live runner both drive this class; only the
Broker implementation differs (SimBroker vs Mt5Broker).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Protocol

from pa_engine.config import Params
from pa_engine.core.ids import stable_id
from pa_engine.core.types import BarFrame, Position, Signal, Trade
from pa_engine.exec.pa_exits import chandelier_sl, mfe_giveback_hit
from pa_engine.exec.rules import breakeven_sl, pre_be_struct_sl2, ratchet_sl_scaled, struct_tighten_sl, trailing_sl
from pa_engine.features.compute import Features
from pa_engine.risk.guard import DayBook, block_reason
from pa_engine.setups.base import Ctx
from pa_engine.setups.library import scan

logger = logging.getLogger(__name__)

SignalFilter = Callable[[Signal, Ctx, int], str | None]  # returns veto reason or None


class Broker(Protocol):
    def pending(self) -> list[Signal]: ...
    def positions(self) -> list[Position]: ...
    def place(self, sig: Signal) -> bool: ...
    def cancel(self, sig_id: str, reason: str) -> None: ...
    def modify_sl(self, pos_id: str, sl: float) -> None: ...
    def close_position(self, pos_id: str, reason: str) -> None: ...


def _hhmm_to_min(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


@dataclass
class EventLog:
    events: list[dict] = field(default_factory=list)
    keep: bool = True
    sink: Callable[[dict], None] | None = None

    def add(self, kind: str, **kw) -> None:
        row = {"kind": kind, **kw}
        if self.keep:
            self.events.append(row)
        if self.sink is not None:
            try:
                self.sink(row)
            except Exception:
                logger.exception("engine event sink failed")


class Engine:
    def __init__(self, params: Params, broker: Broker, *, filters: list[SignalFilter] | None = None,
                 tp1_hook: Callable[[Position], float | None] | None = None, log: EventLog | None = None):
        self.p = params
        self.broker = broker
        self.filters = filters or []
        self.tp1_hook = tp1_hook
        self.book = DayBook()
        self.log = log or EventLog()
        sp = params.session
        self._tz_ms = int(sp.tz_offset_hours * 3_600_000)
        self._start = _hhmm_to_min(sp.entry_start)
        self._end = _hhmm_to_min(sp.entry_end)
        self._flat = _hhmm_to_min(sp.flat_at) if sp.flat_at else None
        self._reentries: list[Trade] = []  # washed-out trades waiting for the next bar close
        self._blackout_logged_day: int | None = None

    # ---- time helpers -------------------------------------------------
    def _local_min(self, ts_ms: int) -> int:
        return int(((ts_ms + self._tz_ms) // 60_000) % 1440)

    def local_day(self, ts_ms: int) -> int:
        return int((ts_ms + self._tz_ms) // 86_400_000)

    def _in_entry_window(self, close_ts: int) -> bool:
        m = self._local_min(close_ts)
        if self._start <= self._end:
            return self._start <= m < self._end
        return m >= self._start or m < self._end

    def _crossed_flat(self, open_ts: int, close_ts: int) -> bool:
        if self._flat is None:
            return False
        a = (open_ts + self._tz_ms) // 60_000
        b = (close_ts + self._tz_ms) // 60_000
        day_flat = (b // 1440) * 1440 + self._flat
        return a < day_flat <= b

    # ---- callbacks from brokers --------------------------------------
    def on_tp1(self, pos: Position) -> float | None:
        if self.tp1_hook is not None:
            return self.tp1_hook(pos)
        return breakeven_sl(pos, self.p.exits)

    # ---- risk units (risk_basis="money") --------------------------------
    def _units(self, meta: dict | None) -> float:
        if self.p.risk.risk_basis != "money":
            return 1.0
        return float((meta or {}).get("risk_units", 1.0))

    def _quote(self, sig: Signal) -> str | None:
        """Size the order now and store its risk in R units on ``sig.meta``; returns a reject reason or None."""
        if self.p.risk.risk_basis != "money":
            return None
        quote = getattr(self.broker, "quote", None)
        if quote is None:
            return None
        units, why = quote(sig)
        if why:
            return why
        sig.meta["risk_units"] = round(float(units), 4)
        return None

    def _stop_cap_ok(self, sig: Signal, f: Features, i: int) -> bool:
        """Enforce max_stop_atr on the stop that will actually be placed.

        make_signal() checks the cap before filters run; a filter that widens the
        stop must raise the cap for its own signal via meta["max_stop_atr"], or the
        order is rejected here.
        """
        atr = float(f.atr[i])
        if not atr > 0:
            return False
        cap = sig.meta.get("max_stop_atr")
        cap = float(cap) if cap is not None else float(self.p.setups.max_stop_atr)
        return abs(float(sig.entry) - float(sig.stop)) <= cap * atr + 1e-9

    @staticmethod
    def _sig_fields(sig: Signal) -> dict:
        """Order snapshot for veto/blocked logs so rejected signals stay replayable."""
        return {
            "side": int(sig.side),
            "entry": round(float(sig.entry), 5),
            "stop": round(float(sig.stop), 5),
            "tp1": round(float(sig.tp1), 5),
            "tp_remote": round(float(sig.tp_remote), 5),
            "entry_type": sig.entry_type,
            "zone_id": sig.zone_id,
            "risk": round(float(sig.risk), 5),
        }

    def _admit(self, sig: Signal) -> bool:
        """Sizing reject + account guard for one candidate order; logs and returns False when blocked."""
        why = self._quote(sig)
        if why:
            self.log.add("blocked", id=sig.id, setup=sig.setup, reason=why.split(" ")[0], detail=why,
                         **self._sig_fields(sig))
            return False
        n_open = len(self.broker.pending()) + len(self.broker.positions())
        reason = block_reason(self.p.risk, self.book, open_risk_r=self.open_risk_r(), open_count=n_open,
                              new_risk_r=self._units(sig.meta))
        if reason:
            self.log.add("blocked", id=sig.id, setup=sig.setup, reason=reason)
            return False
        return True

    def on_trade_closed(self, trade: Trade) -> None:
        self.book.roll(self.local_day(trade.exit_ts))
        self.book.record(trade.r * self._units(trade.meta))
        self.log.add("trade", id=trade.trade_id, setup=trade.setup, r=round(trade.r, 3), reason=trade.exit_reason)
        for flt in self.filters:
            if hasattr(flt, "observe"):
                try:
                    flt.observe(trade.setup, trade.r, trade.exit_ts)
                except Exception:
                    logger.exception("trade observer failed")
        rp = self.p.reentry
        washed = trade.exit_reason == "pre_be" or (rp.after_trail and trade.exit_reason in ("tp1+be", "tp1+trail"))
        if rp.enabled and washed and int((trade.meta or {}).get("reentry_n", 0)) < rp.max_count:
            self._reentries.append(trade)

    # ---- re-entry after a protective-stop washout ----------------------------
    def _reentry_signal(self, t: Trade, bars: BarFrame, i: int, close_ts: int) -> tuple[Signal | None, str]:
        """Limit order at the washed-out fill improved by offset_r x R, same structural stop; or (None, why)."""
        rp, ex, side = self.p.reentry, self.p.exits, t.side
        if close_ts - t.exit_ts > 2 * bars.tf_ms:
            return None, "stale"
        for k in range(i, max(i - 3, -1), -1):
            if int(bars.ts[k]) + bars.tf_ms < t.exit_ts:
                break
            spread = float(bars.spread[k]) if bars.spread[k] > 0 else self.p.costs.default_spread
            adverse = bars.low[k] if side == 1 else bars.high[k] + spread
            if side * (adverse - t.init_sl) <= 0:
                return None, "structure_broken"
        risk0 = abs(t.entry - t.init_sl)
        entry = t.entry - side * rp.offset_r * risk0
        entry = round(round(entry / bars.tick) * bars.tick, 10)
        risk = side * (entry - t.init_sl)
        if risk <= 0:
            return None, "no_room"
        meta = dict(t.meta or {})
        n = int(meta.get("reentry_n", 0)) + 1
        root = meta.get("reentry_of") or t.signal_id
        keep = {k: meta[k] for k in ("features", "regime", "max_stop_atr", "dw_stop_atr") if k in meta}
        sig = Signal(
            id=stable_id("re", t.signal_id, n), setup=t.setup, side=side, entry_type="limit", entry=entry,
            stop=t.init_sl, tp1=entry + side * ex.tp1_r * risk, tp_remote=entry + side * ex.tp_remote_r * risk,
            ts=close_ts, expires_ts=close_ts + rp.valid_bars * bars.tf_ms, zone_id=t.zone_id,
            meta={**keep, "reentry_of": root, "reentry_parent": t.signal_id, "reentry_n": n,
                  **({"risk_mult": float(rp.risk_mult)} if float(rp.risk_mult) > 0 else {})},
        )
        return sig, ""

    def _place_reentries(self, bars: BarFrame, f: Features, i: int, close_ts: int) -> list[Signal]:
        queue, self._reentries = self._reentries, []
        placed: list[Signal] = []
        for t in queue:
            sig, why = self._reentry_signal(t, bars, i, close_ts)
            if sig is None:
                self.log.add("reentry_skip", parent=t.signal_id, reason=why)
                continue
            if any(p.signal.setup == sig.setup and p.side == sig.side and p.signal.zone_id == sig.zone_id
                   for p in self.broker.positions()):
                self.log.add("reentry_skip", parent=t.signal_id, reason="same_zone_open")
                continue
            if not self._stop_cap_ok(sig, f, i):
                self.log.add("veto", id=sig.id, setup=sig.setup, reason="stop_too_wide",
                             **self._sig_fields(sig))
                continue
            if not self._admit(sig):
                continue
            if self.broker.place(sig):
                placed.append(sig)
                self.log.add("placed", id=sig.id, setup=sig.setup, side=sig.side, entry=sig.entry, stop=sig.stop,
                             reentry_of=sig.meta["reentry_of"], reentry_n=sig.meta["reentry_n"])
        return placed

    # ---- main step -----------------------------------------------------
    def open_risk_r(self) -> float:
        risk = sum(self._units(sig.meta) for sig in self.broker.pending())
        for pos in self.broker.positions():
            if pos.side * (pos.sl - pos.fill_price) < 0:
                risk += (self._units(pos.signal.meta) * pos.open_frac * abs(pos.fill_price - pos.sl)
                         / max(pos.init_risk, 1e-12))
        return float(risk)

    def on_bar_close(self, bars: BarFrame, f: Features, i: int) -> list[Signal]:
        open_ts = int(bars.ts[i])
        close_ts = open_ts + bars.tf_ms
        close = float(bars.close[i])
        self.book.roll(self.local_day(close_ts))

        if self._crossed_flat(open_ts, close_ts):
            for sig in list(self.broker.pending()):
                self.broker.cancel(sig.id, "session_flat")
            for pos in list(self.broker.positions()):
                self.broker.close_position(pos.id, "session_flat")

        for sig in list(self.broker.pending()):
            if close_ts >= sig.expires_ts:
                self.broker.cancel(sig.id, "expired")
            elif sig.side * (close - sig.stop) <= 0:
                self.broker.cancel(sig.id, "invalidated")

        ex = self.p.exits
        for pos in list(self.broker.positions()):
            if ex.max_bars_in_trade and (close_ts - pos.fill_ts) // bars.tf_ms - 1 >= ex.max_bars_in_trade:
                self.broker.close_position(pos.id, "time_stop")
                continue
            np_bars = int(getattr(ex, "no_progress_bars", 0) or 0)
            if np_bars and not pos.tp1_done and (close_ts - pos.fill_ts) // bars.tf_ms - 1 >= np_bars:
                risk0 = max(pos.init_risk, 1e-12)
                mfe_r = pos.side * (pos.best - pos.fill_price) / risk0
                if mfe_r < float(getattr(ex, "no_progress_mfe_r", 0.5)):
                    self.log.add("no_progress", id=pos.id, mfe_r=round(mfe_r, 3))
                    self.broker.close_position(pos.id, "no_progress")
                    continue
            if mfe_giveback_hit(pos, close, ex):
                self.log.add("mfe_giveback", id=pos.id, close=close)
                self.broker.close_position(pos.id, "mfe_giveback")
                continue
            new_sl = trailing_sl(pos, f, i, close, ex)
            if new_sl is not None:
                self.broker.modify_sl(pos.id, new_sl)
            new_sl = chandelier_sl(pos, f, i, ex)
            if new_sl is not None:
                self.broker.modify_sl(pos.id, new_sl)
            new_sl = struct_tighten_sl(pos, f, i, ex)
            if new_sl is not None:
                self.broker.modify_sl(pos.id, new_sl)
            new_sl = pre_be_struct_sl2(pos, f, i, close, ex)
            if new_sl is not None:
                self.broker.modify_sl(pos.id, new_sl)
                pos.protected = True

        if not self._in_entry_window(close_ts) or (self._flat is not None and self._local_min(close_ts) >= self._flat):
            for t in self._reentries:
                self.log.add("reentry_skip", parent=t.signal_id, reason="outside_session")
            self._reentries = []
            return []

        if self.p.session.skip_events:
            from pa_engine.data.event_calendar import is_blackout_day

            if is_blackout_day(close_ts, self.p.session.skip_events, self.p.session.tz_offset_hours):
                for t in self._reentries:
                    self.log.add("reentry_skip", parent=t.signal_id, reason="event_blackout")
                self._reentries = []
                day = self.local_day(close_ts)
                if self._blackout_logged_day != day:
                    self._blackout_logged_day = day
                    self.log.add("event_blackout", day=day, events=list(self.p.session.skip_events))
                return []

        placed = self._place_reentries(bars, f, i, close_ts) if self._reentries else []
        ctx = Ctx(bars=bars, f=f, p=self.p, ledger=[])
        seen: set[tuple] = set()
        for sig in scan(ctx, i):
            # Two zones can emit the same side/setup/entry in one bar; place it once.
            dedupe = (sig.setup, sig.side, round(float(sig.entry), 5), round(float(sig.stop), 5))
            if dedupe in seen:
                self.log.add("skipped", id=sig.id, reason="duplicate_signal", **self._sig_fields(sig))
                continue
            seen.add(dedupe)
            veto = next((r for r in (flt(sig, ctx, i) for flt in self.filters) if r), None)
            if veto:
                self.log.add("veto", id=sig.id, setup=sig.setup, reason=veto,
                             **self._sig_fields(sig))
                continue
            # Filters may widen the stop after make_signal() already validated it
            # (downtrend_wide sets dw_stop_atr). Re-check the cap here so the limit
            # is enforced on the stop that is actually placed, not the initial one.
            if not self._stop_cap_ok(sig, f, i):
                self.log.add("veto", id=sig.id, setup=sig.setup, reason="stop_too_wide",
                             **self._sig_fields(sig))
                continue
            for old in list(self.broker.pending()):
                if old.setup == sig.setup and old.side == sig.side:
                    self.broker.cancel(old.id, "replaced")
            # Broker.cancel may retain an order until cancellation is confirmed.
            # Its risk remains reserved and a replacement must wait.
            if any(old.setup == sig.setup and old.side == sig.side for old in self.broker.pending()):
                self.log.add("blocked", id=sig.id, setup=sig.setup, reason="replacement_cancel_unconfirmed")
                continue
            if any(
                p.signal.setup == sig.setup and p.side == sig.side and p.signal.zone_id == sig.zone_id
                for p in self.broker.positions()
            ):
                continue
            if not self._admit(sig):
                continue
            if self.broker.place(sig):
                placed.append(sig)
                self.log.add("placed", id=sig.id, setup=sig.setup, side=sig.side, entry=sig.entry, stop=sig.stop)
        for row in ctx.ledger:
            self.log.add("fb_followed", **row)
        return placed
