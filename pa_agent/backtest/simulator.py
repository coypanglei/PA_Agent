"""OHLC fill simulation for stage-2 decisions (limit / breakout / market)."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Sequence

from pa_agent.data.base import KlineBar
from pa_agent.util.trade_metrics import is_long_direction


class TradeOutcome(str, Enum):
    NO_TRADE = "no_trade"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    STOP = "stop"
    TARGET = "target"
    OPEN = "open"  # still in trade at end of history


@dataclass(frozen=True)
class SimulatedTrade:
    outcome: TradeOutcome
    order_type: str
    direction: str | None
    entry: float | None
    stop: float | None
    take_profit: float | None
    fill_bar_ts: int | None
    exit_bar_ts: int | None
    exit_price: float | None
    pnl_r: float | None  # reward in R-multiples (+1 = full target, -1 = full stop)
    bars_waited_entry: int
    bars_in_trade: int
    note: str = ""


def _skip_order(order_type: str) -> bool:
    ot = (order_type or "").strip()
    if not ot or ot in ("不下单", "no_order", "观望"):
        return True
    return False


def _entry_fill_long(bar: KlineBar, entry: float) -> bool:
    return float(bar.low) <= entry


def _entry_fill_short(bar: KlineBar, entry: float) -> bool:
    return float(bar.high) >= entry


def _cancel_before_fill_long(bar: KlineBar, stop: float) -> bool:
    return float(bar.low) <= stop


def _cancel_before_fill_short(bar: KlineBar, stop: float) -> bool:
    return float(bar.high) >= stop


def _exit_on_bar_long(bar: KlineBar, stop: float, tp: float) -> tuple[str, float] | None:
    low = float(bar.low)
    high = float(bar.high)
    hit_sl = low <= stop
    hit_tp = high >= tp
    if hit_sl and hit_tp:
        return ("stop", stop)
    if hit_sl:
        return ("stop", stop)
    if hit_tp:
        return ("target", tp)
    return None


def _exit_on_bar_short(bar: KlineBar, stop: float, tp: float) -> tuple[str, float] | None:
    low = float(bar.low)
    high = float(bar.high)
    hit_sl = high >= stop
    hit_tp = low <= tp
    if hit_sl and hit_tp:
        return ("stop", stop)
    if hit_sl:
        return ("stop", stop)
    if hit_tp:
        return ("target", tp)
    return None


def _finalize_in_trade(
    *,
    forward_bars: Sequence[KlineBar],
    start_j: int,
    long: bool,
    fill_price: float,
    stop_f: float,
    tp_f: float,
    risk: float,
    ot: str,
    direction: str | None,
    fill_ts: int,
    waited: int,
) -> SimulatedTrade:
    in_trade = 0
    for j in range(start_j, len(forward_bars)):
        b = forward_bars[j]
        in_trade += 1
        hit = _exit_on_bar_long(b, stop_f, tp_f) if long else _exit_on_bar_short(b, stop_f, tp_f)
        if hit:
            kind, px = hit
            pnl = (px - fill_price) if long else (fill_price - px)
            pnl_r = pnl / risk
            outcome = TradeOutcome.STOP if kind == "stop" else TradeOutcome.TARGET
            return SimulatedTrade(
                outcome=outcome,
                order_type=ot,
                direction=direction,
                entry=fill_price,
                stop=stop_f,
                take_profit=tp_f,
                fill_bar_ts=fill_ts,
                exit_bar_ts=int(b.ts_open),
                exit_price=px,
                pnl_r=pnl_r,
                bars_waited_entry=waited,
                bars_in_trade=in_trade,
                note="",
            )

    last = forward_bars[-1]
    mark = float(last.close)
    pnl = (mark - fill_price) if long else (fill_price - mark)
    return SimulatedTrade(
        outcome=TradeOutcome.OPEN,
        order_type=ot,
        direction=direction,
        entry=fill_price,
        stop=stop_f,
        take_profit=tp_f,
        fill_bar_ts=fill_ts,
        exit_bar_ts=int(last.ts_open),
        exit_price=mark,
        pnl_r=pnl / risk,
        bars_waited_entry=waited,
        bars_in_trade=in_trade,
        note="history ended before stop/target",
    )


def simulate_trade_on_bars(
    *,
    order_type: str,
    direction: str | None,
    entry: float,
    stop: float,
    take_profit: float,
    forward_bars: Sequence[KlineBar],
    max_bars_to_fill: int = 40,
) -> SimulatedTrade:
    """Simulate one decision on *forward_bars* (oldest → newest, closed bars only)."""
    ot = (order_type or "").strip()
    if _skip_order(ot):
        return SimulatedTrade(
            outcome=TradeOutcome.NO_TRADE,
            order_type=ot,
            direction=direction,
            entry=None,
            stop=None,
            take_profit=None,
            fill_bar_ts=None,
            exit_bar_ts=None,
            exit_price=None,
            pnl_r=None,
            bars_waited_entry=0,
            bars_in_trade=0,
            note="skipped non-order",
        )

    long = is_long_direction(direction)
    if long is None:
        return SimulatedTrade(
            outcome=TradeOutcome.NO_TRADE,
            order_type=ot,
            direction=direction,
            entry=entry,
            stop=stop,
            take_profit=take_profit,
            fill_bar_ts=None,
            exit_bar_ts=None,
            exit_price=None,
            pnl_r=None,
            bars_waited_entry=0,
            bars_in_trade=0,
            note="unknown direction",
        )

    try:
        entry_f = float(entry)
        stop_f = float(stop)
        tp_f = float(take_profit)
    except (TypeError, ValueError):
        return SimulatedTrade(
            outcome=TradeOutcome.NO_TRADE,
            order_type=ot,
            direction=direction,
            entry=None,
            stop=None,
            take_profit=None,
            fill_bar_ts=None,
            exit_bar_ts=None,
            exit_price=None,
            pnl_r=None,
            bars_waited_entry=0,
            bars_in_trade=0,
            note="invalid prices",
        )

    if not forward_bars:
        return SimulatedTrade(
            outcome=TradeOutcome.EXPIRED,
            order_type=ot,
            direction=direction,
            entry=entry_f,
            stop=stop_f,
            take_profit=tp_f,
            fill_bar_ts=None,
            exit_bar_ts=None,
            exit_price=None,
            pnl_r=0.0,
            bars_waited_entry=0,
            bars_in_trade=0,
            note="no forward bars",
        )

    for i, bar in enumerate(forward_bars):
        if i >= max_bars_to_fill:
            return SimulatedTrade(
                outcome=TradeOutcome.EXPIRED,
                order_type=ot,
                direction=direction,
                entry=entry_f,
                stop=stop_f,
                take_profit=tp_f,
                fill_bar_ts=None,
                exit_bar_ts=None,
                exit_price=None,
                pnl_r=0.0,
                bars_waited_entry=max_bars_to_fill,
                bars_in_trade=0,
                note=f"no fill within {max_bars_to_fill} bars",
            )

        waited = i + 1

        filled = False
        fill_price = entry_f
        if ot == "市价单":
            filled = True
            fill_price = float(bar.open)
        elif ot in ("限价单", "突破单"):
            if long:
                filled = (
                    float(bar.high) >= entry_f if ot == "突破单" else _entry_fill_long(bar, entry_f)
                )
            else:
                filled = (
                    float(bar.low) <= entry_f if ot == "突破单" else _entry_fill_short(bar, entry_f)
                )

        if not filled and ot in ("限价单", "突破单"):
            # Limit geometry: for shorts entry < stop (price up hits entry first); longs entry > stop.
            if long:
                if _cancel_before_fill_long(bar, stop_f) and not _entry_fill_long(bar, entry_f):
                    return SimulatedTrade(
                        outcome=TradeOutcome.CANCELLED,
                        order_type=ot,
                        direction=direction,
                        entry=entry_f,
                        stop=stop_f,
                        take_profit=tp_f,
                        fill_bar_ts=None,
                        exit_bar_ts=int(bar.ts_open),
                        exit_price=None,
                        pnl_r=0.0,
                        bars_waited_entry=waited,
                        bars_in_trade=0,
                        note="stop touched before entry (plan invalid)",
                    )
            elif _cancel_before_fill_short(bar, stop_f) and not _entry_fill_short(bar, entry_f):
                return SimulatedTrade(
                    outcome=TradeOutcome.CANCELLED,
                    order_type=ot,
                    direction=direction,
                    entry=entry_f,
                    stop=stop_f,
                    take_profit=tp_f,
                    fill_bar_ts=None,
                    exit_bar_ts=int(bar.ts_open),
                    exit_price=None,
                    pnl_r=0.0,
                    bars_waited_entry=waited,
                    bars_in_trade=0,
                    note="stop touched before entry (plan invalid)",
                )
        elif ot not in ("市价单", "限价单", "突破单"):
            return SimulatedTrade(
                outcome=TradeOutcome.NO_TRADE,
                order_type=ot,
                direction=direction,
                entry=entry_f,
                stop=stop_f,
                take_profit=tp_f,
                fill_bar_ts=None,
                exit_bar_ts=None,
                exit_price=None,
                pnl_r=None,
                bars_waited_entry=waited,
                bars_in_trade=0,
                note=f"unsupported order_type={ot}",
            )

        if not filled:
            continue

        fill_ts = int(bar.ts_open)
        risk = (fill_price - stop_f) if long else (stop_f - fill_price)
        # Limit/breakout: do not allow stop/target on the same bar as the fill.
        exit_from = i + 1 if ot in ("限价单", "突破单") else i
        if ot == "市价单":
            reward_check = (tp_f - fill_price) if long else (fill_price - tp_f)
            if risk <= 0 or reward_check <= 0:
                return SimulatedTrade(
                    outcome=TradeOutcome.CANCELLED,
                    order_type=ot,
                    direction=direction,
                    entry=fill_price,
                    stop=stop_f,
                    take_profit=tp_f,
                    fill_bar_ts=fill_ts,
                    exit_bar_ts=fill_ts,
                    exit_price=fill_price,
                    pnl_r=0.0,
                    bars_waited_entry=waited,
                    bars_in_trade=0,
                    note="market fill broke stop/tp geometry",
                )
        else:
            risk = (entry_f - stop_f) if long else (stop_f - entry_f)
            if risk <= 0:
                return SimulatedTrade(
                    outcome=TradeOutcome.NO_TRADE,
                    order_type=ot,
                    direction=direction,
                    entry=entry_f,
                    stop=stop_f,
                    take_profit=tp_f,
                    fill_bar_ts=None,
                    exit_bar_ts=None,
                    exit_price=None,
                    pnl_r=None,
                    bars_waited_entry=waited,
                    bars_in_trade=0,
                    note="invalid risk",
                )

        return _finalize_in_trade(
            forward_bars=forward_bars,
            start_j=exit_from,
            long=long,
            fill_price=fill_price,
            stop_f=stop_f,
            tp_f=tp_f,
            risk=risk,
            ot=ot,
            direction=direction,
            fill_ts=fill_ts,
            waited=waited,
        )

    return SimulatedTrade(
        outcome=TradeOutcome.EXPIRED,
        order_type=ot,
        direction=direction,
        entry=entry_f,
        stop=stop_f,
        take_profit=tp_f,
        fill_bar_ts=None,
        exit_bar_ts=None,
        exit_price=None,
        pnl_r=0.0,
        bars_waited_entry=len(forward_bars),
        bars_in_trade=0,
        note="no fill before history end",
    )
